"""Situational transition matrices and a fading θ: are the matrices different, and do they forecast better?

Groups: inning group (1-3, 4-6, 7+; extra innings count as 7+) x the batting team's lead when the
half-inning began (behind, tied, ahead). Model details: src/mlb_kalshi/situational.py.

  A. Are the 9 matrices different?
     A1  runs per half-inning by group, all four seasons;
     A2  the same late in the game, in evenly matched games only (a check on team quality);
     A3  held-out log-likelihood of plate-appearance outcomes, situational vs league-wide matrix.
         The shrinkage alpha is chosen by fitting on 2023 and scoring 2024; the test fits on 2023-24
         and scores 2025-26.
  B. Do they forecast better? Every evaluation PA in results/evaluation/predictions_by_pa.csv.gz is
     re-forecast by {league-wide, situational} matrices x {no fading, exponential rho, step lam},
     trained on strictly earlier seasons only (2023-24 for 2025 games, 2023-25 for 2026 games). θ0 is
     re-solved per game so first pitch equals Kalshi's pregame price. The fading parameter is chosen on
     2025 games and tested on 2026 games.
  C. Whole games simulated with four models (trained on 2023-24) vs the actual 2025-26 games:
     the one-run games, blowouts and extra innings the original chain gets wrong.

    python -m scripts.situational --transitions data_local/train2023_2024/training/transitions.csv \
        data_local/seasons2025_2026/training/transitions.csv --out results/situational

A few minutes on 8 cores.
"""

import os

# One math-library thread per process: the workers run in parallel already, and letting each start its own
# thread pool made a model 30x slower. Must be set before numpy is imported.
for _var in ("OMP_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS", "VECLIB_MAXIMUM_THREADS"):
    os.environ.setdefault(_var, "1")

import argparse
import csv
import gzip
import json
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

from src.mlb_kalshi.kalshi import write_csv
from src.mlb_kalshi.metrics import bootstrap_gap, game_bootstrap, log_loss, squared_errors
from src.mlb_kalshi.model import EMPTY, END, normalize, read_transitions, run_expectancy, solve_theta, transition_of
from src.mlb_kalshi.situational import (INNING_GROUPS, LEAD_GROUPS, SituationalWinModel, add_start_lead,
                                        exponential_weights, group_of, grouped_counts, pooled_kernels,
                                        simulate_games, smoothed_kernels, step_weights, theta_curve)

TRAIN_FOR = {"2025": ("2023", "2024"), "2026": ("2023", "2024", "2025")}     # strictly earlier seasons
ALPHAS = [1, 3, 10, 30, 100, 300, 1000, 3000, 10000]
FADES = [("none", 1.0)] + [("exp", r) for r in (0.95, 0.9, 0.85, 0.8, 0.7, 0.6)] + \
        [("step", lam) for lam in (0.75, 0.5, 0.25, 0.0)]
GRID_STEP = 0.005
EVEN = (0.45, 0.55)                    # "evenly matched": pregame home price in this range
FLOOR = 1e-6                           # probability floor for log-likelihoods of unseen transitions


def weights(shape, param):
    return np.ones(10) if shape == "none" else exponential_weights(param) if shape == "exp" else step_weights(param)


def label(kind, shape, param):
    fade = "no fading" if shape == "none" else f"exp ρ={param:g}" if shape == "exp" else f"step λ={param:g}"
    return f"{kind}, {fade}"


def theta_grid_for(kernels, w, RE):
    """θ0 grid: the original ±0.6 widened by how much the schedule shrinks θ over 9 innings (cap ±1.2),
    in steps of 0.005. With no fading this is exactly model.theta_grid's grid."""
    half = min(1.2, 0.6 * 9 / w[:9].sum())
    half = round(half / GRID_STEP) * GRID_STEP
    return theta_curve(kernels, w, RE, -half, half, int(round(2 * half / GRID_STEP)) + 1)


def mean_se(x):
    x = np.asarray(x, float)
    return x.mean(), x.std(ddof=1) / len(x) ** 0.5


# ---------------------------------------------------------------------------------------- data

def load(paths):
    rows = add_start_lead(read_transitions(paths))
    seasons = sorted({r["season"] for r in rows})
    by_season = defaultdict(list)
    for r in rows:
        by_season[r["season"]].append(r)
    counts = {s: grouped_counts(by_season[s]) for s in seasons}
    return rows, by_season, counts


def half_innings(rows):
    """Regulation half-innings that start with 0 outs and the bases empty and are played to three outs.
    The bottom of the 9th is left out: it stops early on a walk-off."""
    out, current = [], None
    for r in sorted(rows, key=lambda r: (r["gamePk"], int(r["pa_index"]))):
        key = (r["gamePk"], r["inning"], r["half"])
        if current is None or current["key"] != key:
            current = {"key": key, "gamePk": r["gamePk"], "inning": int(r["inning"]), "half": r["half"],
                       "start_lead": r["start_lead"], "runs": 0, "first_ok": int(r["outs"]) == 0 and not r["bases"],
                       "complete": False}
            out.append(current)
        current["runs"] += int(r["runs"])
        ends = (r["next_inning"], r["next_half"]) != (r["inning"], r["half"]) or int(r["next_outs"] or 0) >= 3
        current["complete"] = ends
    return [h for h in out if h["first_ok"] and h["complete"] and h["inning"] <= 9
            and not (h["inning"] == 9 and h["half"] == "bottom")]


def pa_arrays(rows):
    """One entry per PA with a known outcome: group, runs, from-state, to-state, game."""
    keep = [(group_of(r), transition_of(r), r["gamePk"]) for r in rows]
    keep = [(g, t, pk) for g, t, pk in keep if t is not None]
    g = np.array([k[0] for k in keep])
    t = np.array([k[1] for k in keep])
    return {"i": g[:, 0], "l": g[:, 1], "r": t[:, 0], "s": t[:, 1], "n": t[:, 2],
            "game": np.array([k[2] for k in keep])}


def loglik(kernels, pa):
    return np.log(np.clip(kernels[pa["i"], pa["l"], pa["r"], pa["s"], pa["n"]], FLOOR, None))


# ---------------------------------------------------------------------------------------- part A

def part_a(by_season, counts, games_csv):
    report, summary = ["## A. Are the 9 matrices different?", ""], {}
    every = [h for s in by_season for h in half_innings(by_season[s])]

    # A1. Runs per half-inning by group.
    table = ["| Innings | " + " | ".join(f"{g}: half-innings, runs" for g in LEAD_GROUPS) + " | Ahead − behind |",
             "|---|---|---|---|---|"]
    a1 = []
    for i, name in enumerate(INNING_GROUPS):
        cells, means = [], {}
        for l, lead in enumerate(LEAD_GROUPS):
            runs = [h["runs"] for h in every if (min(2, (h["inning"] - 1) // 3), int(np.sign(h["start_lead"])) + 1) == (i, l)]
            m, se = mean_se(runs)
            means[lead] = (m, se, len(runs))
            cells.append(f"{len(runs):,}, {m:.3f} ± {se:.3f}")
            a1.append({"innings": name, "lead": lead, "half_innings": len(runs), "runs": m, "se": se})
        diff = means["ahead"][0] - means["behind"][0]
        se = (means["ahead"][1] ** 2 + means["behind"][1] ** 2) ** 0.5
        table.append(f"| {name.replace('7+', '7–9').replace('-', '–')} | " + " | ".join(cells) + f" | {diff:+.3f} (z = {diff / se:+.1f}) |")
    summary["runs_by_group"] = a1
    report += ["### A1. Runs per half-inning, by inning and the batting team's lead at the start of the half-inning", "",
               f"All four seasons, {len(every):,} half-innings that start with 0 outs and the bases empty "
               "(innings 1–9, bottom of the 9th left out because it stops at a walk-off). ± is one standard error; "
               "z = difference / its standard error, and |z| above about 2 is unlikely to be chance.", ""] + table + [""]

    # A2. Team-quality check: late innings, evenly matched games only.
    with games_csv.open(encoding="utf-8") as source:
        pregame = {r["gamePk"]: float(r["pregame_mid"]) for r in csv.DictReader(source)}
    late = [h for s in ("2025", "2026") for h in half_innings(by_season.get(s, [])) if h["inning"] >= 7
            and h["gamePk"] in pregame]
    table = ["| Games | Behind: half-innings, runs | Tied | Ahead | Ahead − behind |", "|---|---|---|---|---|"]
    a2 = []
    for name, keep in [("All 2025–26 evaluation games", lambda pk: True),
                       (f"Evenly matched (pregame {EVEN[0]:.2f}–{EVEN[1]:.2f})",
                        lambda pk: EVEN[0] <= pregame[pk] <= EVEN[1])]:
        stats = {}
        for l, lead in enumerate(LEAD_GROUPS):
            runs = [h["runs"] for h in late if keep(h["gamePk"]) and int(np.sign(h["start_lead"])) + 1 == l]
            stats[lead] = (*mean_se(runs), len(runs))
        diff = stats["ahead"][0] - stats["behind"][0]
        se = (stats["ahead"][1] ** 2 + stats["behind"][1] ** 2) ** 0.5
        a2.append({"games": name, **{f"{k}_runs": v[0] for k, v in stats.items()}, "diff": diff, "se": se})
        table.append(f"| {name} | " + " | ".join(f"{v[2]:,}, {v[0]:.3f} ± {v[1]:.3f}" for v in stats.values())
                     + f" | {diff:+.3f} ± {se:.3f} |")
    summary["even_games_check"] = a2
    report += ["### A2. Is it team quality? Innings 7–9, all games vs evenly matched games", "",
               "A team that is behind late is more often the weaker team, and θ already accounts for team "
               "strength. If the late behind/ahead gap were only team quality, it would shrink in games the market "
               "priced as even.", ""] + table + [""]

    # A3. Held-out log-likelihood.
    pa = {s: pa_arrays(by_season[s]) for s in by_season}
    concat = lambda seasons: {k: np.concatenate([pa[s][k] for s in seasons]) for k in pa[seasons[0]]}
    choose_rows = []
    pooled_23 = pooled_kernels(normalize(counts["2023"].sum(axis=(0, 1))))
    base = loglik(pooled_23, pa["2024"]).mean()
    for alpha in ALPHAS:
        kernels, _ = smoothed_kernels(counts["2023"], alpha)
        choose_rows.append({"alpha": alpha, "gain_per_pa": loglik(kernels, pa["2024"]).mean() - base})
    alpha = max(choose_rows, key=lambda r: r["gain_per_pa"])["alpha"]
    train = counts["2023"] + counts["2024"]
    held = concat(["2025", "2026"])
    sit, _ = smoothed_kernels(train, alpha)
    pool = pooled_kernels(normalize(train.sum(axis=(0, 1))))
    ll_sit, ll_pool = loglik(sit, held), loglik(pool, held)
    plan = game_bootstrap(held["game"], 1000, 0)
    gain, lo, hi = bootstrap_gap(ll_sit, ll_pool, plan)
    table = ["| Group | Held-out PAs | Gain per PA (95% CI) | Probability on what happened |", "|---|---|---|---|"]
    a3 = []
    for i, iname in enumerate(INNING_GROUPS):
        for l, lname in enumerate(LEAD_GROUPS):
            m = (held["i"] == i) & (held["l"] == l)
            sub = {k: v[m] for k, v in held.items()}
            g, glo, ghi = bootstrap_gap(ll_sit[m], ll_pool[m], game_bootstrap(sub["game"], 1000, 0))
            a3.append({"innings": iname, "lead": lname, "pas": int(m.sum()), "gain": g, "lo": glo, "hi": ghi})
            table.append(f"| {iname.replace('-', '–')}, {lname} | {m.sum():,} | {g:+.4f} ({glo:+.4f}, {ghi:+.4f}) | "
                         f"{100 * np.expm1(g):+.2f}% |")
    table.append(f"| **All** | {len(ll_sit):,} | **{gain:+.4f} ({lo:+.4f}, {hi:+.4f})** | "
                 f"**{100 * np.expm1(gain):+.2f}%** |")
    summary["holdout_loglik"] = {"alpha": alpha, "choose_alpha_2023_to_2024": choose_rows,
                                 "gain": gain, "lo": lo, "hi": hi, "by_group": a3}
    report += ["### A3. Do the situational matrices predict held-out plate appearances better?", "",
               "For each held-out plate appearance, take the log of the probability each matrix gave to what "
               "actually happened (its next base/out state and runs). A higher average means better predictions. "
               "The data were never used for fitting, so extra parameters cannot win by memorizing. The last column "
               "turns the gain into a percentage: on average, how much more probability the situational matrices "
               "put on the observed outcome. The 95% interval resamples whole games.", "",
               f"Rows with few plate appearances are shrunk toward the league-wide matrix with α = {alpha} "
               "pseudo plate appearances. α was picked by fitting on 2023 and scoring 2024: "
               + ", ".join(f"α = {r['alpha']}: {r['gain_per_pa']:+.4f}" for r in choose_rows)
               + ". Test: fit on 2023–24, score 2025–26.", ""] + table + [""]
    return report, summary, alpha


# ---------------------------------------------------------------------------------------- part B

_DATA = {}


def _init(data):
    _DATA.update(data)


def _forecast(task):
    """Forecast every evaluation PA under one (matrix kind, fading shape, parameter)."""
    kind, shape, param = task
    w = weights(shape, param)
    out = np.empty(len(_DATA["pa"]))
    theta0 = {}
    for season, games in _DATA["games_by_season"].items():
        kernels, RE = _DATA["kernels"][(kind, season)]
        curve = theta_grid_for(kernels, w, RE)
        for pk in games:
            t = solve_theta(_DATA["pregame"][pk], *curve)
            model = SituationalWinModel(kernels, t, w, RE)
            if abs(model.pregame() - _DATA["pregame"][pk]) > 1e-3:
                raise ValueError(f"θ0 for {pk} misses the pregame price")
            theta0[pk] = t
            for j in _DATA["pa_by_game"][pk]:
                out[j] = model.win_prob(*_DATA["pa"][j])
    return task, out, theta0


def read_predictions(path):
    with gzip.open(path, "rt", encoding="utf-8", newline="") as source:
        return list(csv.DictReader(source))


def summarize(p, y, kalshi, base, games):
    """Brier, log loss, and gaps vs Kalshi and vs the original model, with game-bootstrap 95% intervals."""
    plan = game_bootstrap(games, 1000, 0)
    err = squared_errors(p, y)
    vs_k = bootstrap_gap(err, squared_errors(kalshi, y), plan)
    vs_b = bootstrap_gap(err, squared_errors(base, y), plan)
    return {"brier": float(err.mean()), "log_loss": log_loss(p, y), "vs_kalshi": vs_k, "vs_original": vs_b}


def gap(g):
    return f"{g[0]:+.4f} ({g[1]:+.4f}, {g[2]:+.4f})"


def part_b(by_season, counts, alpha, pred_path, games_csv, workers):
    obs = read_predictions(pred_path)
    start_d = {}
    for s in ("2025", "2026"):
        for r in by_season[s]:
            start_d[(r["gamePk"], r["inning"], r["half"])] = r["start_lead"] if r["half"] == "bottom" else -r["start_lead"]
    pa = [(int(o["inning"]), o["half"], int(o["outs"]), o["bases"], int(o["score_diff"]),
           start_d[(o["gamePk"], o["inning"], o["half"])]) for o in obs]
    pa_by_game = defaultdict(list)
    for j, o in enumerate(obs):
        pa_by_game[o["gamePk"]].append(j)
    with games_csv.open(encoding="utf-8") as source:
        game_rows = list(csv.DictReader(source))
    pregame = {r["gamePk"]: float(r["pregame_mid"]) for r in game_rows}
    games_by_season = {s: [r["gamePk"] for r in game_rows if r["season"] == s] for s in TRAIN_FOR}
    kernels = {}
    for season, train in TRAIN_FOR.items():
        C = sum(counts[s] for s in train)
        M = normalize(C.sum(axis=(0, 1)))
        RE = run_expectancy(M)
        kernels[("league-wide", season)] = (np.ascontiguousarray(pooled_kernels(M)), RE)
        kernels[("situational", season)] = (smoothed_kernels(C, alpha)[0], RE)
    data = {"pa": pa, "pa_by_game": dict(pa_by_game), "pregame": pregame, "games_by_season": games_by_season,
            "kernels": kernels}
    tasks = [(kind, shape, param) for kind in ("league-wide", "situational") for shape, param in FADES]
    forecasts, theta0 = {}, {}
    with ProcessPoolExecutor(workers, initializer=_init, initargs=(data,)) as pool:
        for task, p, t0 in pool.map(_forecast, tasks):
            forecasts[task], theta0[task] = p, t0
            print(f"  done: {label(*task)}", flush=True)

    y = np.array([float(o["home_win"]) for o in obs])
    kalshi = np.array([float(o["kalshi"]) for o in obs])
    season = np.array([o["season"] for o in obs])
    games = np.array([o["gamePk"] for o in obs])
    inning = np.array([int(o["inning"]) for o in obs])
    original = forecasts[("league-wide", "none", 1.0)]
    reproduce = float(np.abs(original - np.array([float(o["earlier_theta"]) for o in obs])).max())
    if reproduce > 1e-5:
        raise ValueError(f"League-wide, no fading does not reproduce earlier_theta (max diff {reproduce})")

    def stats(task, mask):
        return summarize(forecasts[task][mask], y[mask], kalshi[mask], original[mask], games[mask])

    sweep, chosen = [], {}
    for task in tasks:
        row = {"matrices": task[0], "fading": task[1], "param": task[2]}
        for s in ("2025", "2026", "all"):
            m = np.ones(len(y), bool) if s == "all" else season == s
            r = stats(task, m)
            row.update({f"brier_{s}": r["brier"], f"log_loss_{s}": r["log_loss"],
                        f"vs_kalshi_{s}": r["vs_kalshi"][0], f"vs_kalshi_{s}_lo": r["vs_kalshi"][1],
                        f"vs_kalshi_{s}_hi": r["vs_kalshi"][2], f"vs_original_{s}": r["vs_original"][0],
                        f"vs_original_{s}_lo": r["vs_original"][1], f"vs_original_{s}_hi": r["vs_original"][2]})
        t0 = np.array(list(theta0[task].values()))
        row.update({"theta0_median": float(np.median(t0)), "theta0_p05": float(np.percentile(t0, 5)),
                    "theta0_p95": float(np.percentile(t0, 95))})
        sweep.append(row)
    for kind in ("league-wide", "situational"):
        for shape in ("exp", "step"):
            options = [r for r in sweep if r["matrices"] == kind and r["fading"] in (shape, "none")]
            best = min(options, key=lambda r: r["brier_2025"])
            chosen[(kind, shape)] = (kind, best["fading"], best["param"])

    report = ["## B. Do they forecast better?", "",
              f"{len(y):,} evaluation plate appearances in {len(pregame):,} games. Every forecast is trained only on "
              "earlier seasons (2023–24 for 2025 games, 2023–25 for 2026 games) and starts each game at Kalshi's "
              "pregame price. **vs original** is the change in MSPE against the original model (league-wide matrix, "
              "no fading); negative is better. Intervals resample whole games (1,000 draws).", "",
              f"Check: the league-wide, no-fading forecasts reproduce `earlier_theta` in predictions_by_pa.csv.gz "
              f"(largest difference {reproduce:.1e}).", "",
              "### B1. Every model. The fading parameter is chosen on 2025 and tested on 2026", "",
              "| Matrices | Fading | Median θ0 (5th–95th pct.) | 2025 MSPE (choose) | 2026 MSPE (test) | "
              "2026 vs original | 2026 vs Kalshi |", "|---|---|---|---|---|---|---|"]
    for r in sweep:
        fade = "none" if r["fading"] == "none" else f"{r['fading']} {r['param']:g}"
        mark = " ◀" if (r["matrices"], r["fading"], r["param"]) in chosen.values() and r["fading"] != "none" else ""
        report.append(f"| {r['matrices']} | {fade}{mark} | {r['theta0_median']:+.3f} ({r['theta0_p05']:+.3f}, "
                      f"{r['theta0_p95']:+.3f}) | {r['brier_2025']:.5f} | {r['brier_2026']:.5f} | "
                      f"{gap((r['vs_original_2026'], r['vs_original_2026_lo'], r['vs_original_2026_hi']))} | "
                      f"{gap((r['vs_kalshi_2026'], r['vs_kalshi_2026_lo'], r['vs_kalshi_2026_hi']))} |")
    report += ["", "◀ = lowest 2025 MSPE for that matrix type and fading shape (no fading counts as a candidate). "
               "Kalshi's MSPE: 2025 "
               f"{squared_errors(kalshi[season == '2025'], y[season == '2025']).mean():.5f}, 2026 "
               f"{squared_errors(kalshi[season == '2026'], y[season == '2026']).mean():.5f}.", ""]

    finalists = list(dict.fromkeys([("league-wide", "none", 1.0), ("situational", "none", 1.0),
                                    *chosen.values()]))
    report += ["### B2. Test season 2026, by inning", "",
               "| Model | Innings | PAs | Kalshi MSPE | Model MSPE | vs original | vs Kalshi |",
               "|---|---|---|---|---|---|---|"]
    by_inning = []
    for task in finalists:
        for name, lo, hi in [("1-3", 1, 3), ("4-6", 4, 6), ("7-9", 7, 9), ("10+", 10, 99)]:
            m = (season == "2026") & (inning >= lo) & (inning <= hi)
            r = stats(task, m)
            by_inning.append({"model": label(*task), "innings": name, **r})
            report.append(f"| {label(*task)} | {name} | {m.sum():,} | "
                          f"{squared_errors(kalshi[m], y[m]).mean():.4f} | {r['brier']:.4f} | "
                          f"{'—' if task == finalists[0] else gap(r['vs_original'])} | {gap(r['vs_kalshi'])} |")
    report += ["", "### B3. All evaluation games (2025–26)", "",
               "The fading parameters here were chosen on 2025, so 2025 is in-sample for them.", "",
               "| Model | MSPE | Log loss | vs original | vs Kalshi |", "|---|---|---|---|---|"]
    for task in finalists:
        r = stats(task, np.ones(len(y), bool))
        report.append(f"| {label(*task)} | {r['brier']:.4f} | {r['log_loss']:.4f} | "
                      f"{'—' if task == finalists[0] else gap(r['vs_original'])} | {gap(r['vs_kalshi'])} |")
    report.append("")
    summary = {"reproduce_max_diff": reproduce, "sweep": sweep, "chosen": {f"{k[0]}, {k[1]}": label(*v) for k, v in chosen.items()},
               "by_inning_2026": by_inning}
    return report, summary, sweep, chosen


# ---------------------------------------------------------------------------------------- part C

def observed_games(rows):
    """Final runs, last inning and walk-off flag of each complete game (same rules as scripts.simulate)."""
    by_game = {}
    for r in sorted(rows, key=lambda r: (r["gamePk"], int(r["pa_index"]))):
        g = by_game.setdefault(r["gamePk"], {"home": 0, "away": 0, "inning": 0, "last": None})
        g["home" if r["half"] == "bottom" else "away"] += int(r["runs"])
        g["inning"] = max(g["inning"], int(r["inning"]))
        g["last"] = r
    out = {}
    for pk, g in by_game.items():
        last = g["last"]
        complete = g["inning"] >= 9 and (int(last["next_outs"]) >= 3 or
                                         (last["half"] == "bottom" and g["home"] > g["away"]))
        if complete:
            out[pk] = {"home": g["home"], "away": g["away"], "innings": g["inning"],
                       "walk_off": last["half"] == "bottom" and g["home"] > g["away"] and int(last["next_outs"]) < 3}
    return out


def game_stats(home, away, innings, walk_off):
    return {"P(home team wins)": home > away, "P(extra innings)": innings >= 10, "P(walk-off win)": walk_off,
            "P(one-run game)": np.abs(home - away) == 1, "P(margin of 5 or more)": np.abs(home - away) >= 5,
            "Runs per game, both teams": home + away}


def part_c(by_season, counts, alpha, chosen, games_csv, reps, seed):
    with games_csv.open(encoding="utf-8") as source:
        pregame = {r["gamePk"]: float(r["pregame_mid"]) for r in csv.DictReader(source)}
    held = [r for s in ("2025", "2026") for r in by_season[s] if r["gamePk"] in pregame]
    observed = observed_games(held)
    pks = sorted(observed)
    o = {k: np.array([observed[pk][k] for pk in pks]) for k in ("home", "away", "innings", "walk_off")}
    obs_stats = game_stats(o["home"], o["away"], o["innings"], o["walk_off"])

    C = counts["2023"] + counts["2024"]
    M = normalize(C.sum(axis=(0, 1)))
    RE = run_expectancy(M)
    kernels = {"league-wide": pooled_kernels(M), "situational": smoothed_kernels(C, alpha)[0]}
    models = list(dict.fromkeys([("league-wide", "none", 1.0), ("situational", "none", 1.0),
                                 chosen[("league-wide", "exp")], chosen[("situational", "exp")]]))
    rng = np.random.default_rng(seed)
    sims = {}
    for kind, shape, param in models:
        w = weights(shape, param)
        curve = theta_grid_for(kernels[kind], w, RE)
        theta0 = np.repeat([solve_theta(pregame[pk], *curve) for pk in pks], reps)
        sim = simulate_games(kernels[kind], w, RE, theta0, rng)
        sims[label(kind, shape, param)] = game_stats(sim["home"], sim["away"], sim["innings"], sim["walk_off"])
        print(f"  simulated: {label(kind, shape, param)}", flush=True)

    names = list(sims)
    report = ["## C. Whole games: do the new models fix the original chain's misses?", "",
              f"Matrices fitted on 2023–24. Each of {len(pks):,} complete 2025–26 evaluation games is simulated "
              f"{reps} times with its own θ0 (first pitch = Kalshi's pregame price). z = (observed − simulated) / "
              "standard error; the original chain's misses are the rows with |z| above 3.", "",
              "| Statistic | Observed | " + " | ".join(f"{n}: simulated (z)" for n in names) + " |",
              "|---|---|" + "---|" * len(names)]
    rows = []
    for stat, ob in obs_stats.items():
        ob = np.asarray(ob, float)
        cells = []
        for n in names:
            s = np.asarray(sims[n][stat], float)
            se = (ob.var(ddof=1) / len(ob) + s.var(ddof=1) / len(s)) ** 0.5
            z = (ob.mean() - s.mean()) / se
            cells.append(f"{s.mean():.3f} ({z:+.1f})")
            rows.append({"statistic": stat, "model": n, "simulated": s.mean(), "observed": ob.mean(), "z": z})
        report.append(f"| {stat} | {ob.mean():.3f} | " + " | ".join(cells) + " |")
    return report + [""], rows


# ---------------------------------------------------------------------------------------- main

def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--transitions", type=Path, nargs="+", required=True)
    parser.add_argument("--predictions", type=Path, default=Path("results/evaluation/predictions_by_pa.csv.gz"))
    parser.add_argument("--games", type=Path, default=Path("results/evaluation/games.csv"))
    parser.add_argument("--out", type=Path, default=Path("results/situational"))
    parser.add_argument("--parts", default="ABC")
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--reps", type=int, default=25)
    parser.add_argument("--seed", type=int, default=2026)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)

    rows, by_season, counts = load(args.transitions)
    print(f"Loaded {len(rows):,} plate appearances", flush=True)
    report = ["# Situational matrices and a fading θ", "",
              "Generated by `python -m scripts.situational`. Model: `src/mlb_kalshi/situational.py`. Groups: inning "
              "1–3, 4–6, 7+ (extra innings count as 7+) × the batting team's lead when the half-inning began "
              "(behind, tied, ahead). Explanation and conclusions: docs/model_and_results.md, section 9.", ""]
    summary = {}
    a_report, summary["A"], alpha = part_a(by_season, counts, args.games)
    if "A" in args.parts:
        report += a_report
    print(f"Part A done (alpha = {alpha})", flush=True)
    chosen = {(k, s): (k, "none", 1.0) for k in ("league-wide", "situational") for s in ("exp", "step")}
    if "B" in args.parts:
        b_report, summary["B"], sweep, chosen = part_b(by_season, counts, alpha, args.predictions, args.games,
                                                       args.workers)
        report += b_report
        write_csv(args.out / "sweep.csv", sweep, list(sweep[0]))
    if "C" in args.parts:
        c_report, summary["C"] = part_c(by_season, counts, alpha, chosen, args.games, args.reps, args.seed)
        report += c_report
    (args.out / "SITUATIONAL.md").write_text("\n".join(report) + "\n", encoding="utf-8")
    (args.out / "summary.json").write_text(json.dumps(summary, indent=1, default=float) + "\n")
    print(f"Wrote {args.out / 'SITUATIONAL.md'}")


if __name__ == "__main__":
    main()

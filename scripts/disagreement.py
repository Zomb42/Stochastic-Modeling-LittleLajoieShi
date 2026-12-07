"""When the Markov chain and Kalshi disagree, who turns out right? And a team case study.

Reads only committed files, so it runs offline in under a minute:
results/evaluation/predictions_by_pa.csv.gz (every scored plate appearance), results/evaluation/games.csv
(pregame price and result per game), and data/catalog (team names, dates, final records).

The model is `earlier_theta`: the league-wide chain trained only on seasons before the game, started at
Kalshi's pregame price through θ. Notation: m = model, k = Kalshi midpoint, Y = 1 if the home team won,
D = m - k (the model's disagreement, toward the home team).

  A. Scoring a probability that moves: Brier score by half-inning for Kalshi, the model, the pregame price
     held fixed, and a coin flip; and the share of the pregame-only error that in-game updating removes.
  B. When the model goes against Kalshi: who was closer to the result, the share of the disagreement that
     came true (beta, src/mlb_kalshi/metrics.py) by situation, 2025 and 2026 separately, and what acting on
     the disagreement at Kalshi's price would have returned (before fees; not a backtest).
  C. Teams: wins above Kalshi's pregame expectation for all 60 team-seasons, the luck of the best and worst
     record (simulation), pregame calibration, and a case study of MIL, TEX and COL.

    python -m scripts.disagreement --out results/disagreement
"""

import argparse
import csv
import gzip
import json
from collections import defaultdict
from pathlib import Path

import numpy as np

from src.mlb_kalshi.kalshi import write_csv
from src.mlb_kalshi.metrics import bootstrap_ratio, disagreement_share, game_bootstrap

MODEL = "earlier_theta"
CASE_TEAMS = {"Milwaukee Brewers": "MIL", "Texas Rangers": "TEX", "Colorado Rockies": "COL"}
INNING_GROUPS = [("1–3", 1, 3), ("4–6", 4, 6), ("7–9", 7, 9), ("10+", 10, 99)]
AGREE = 0.0005           # |D| below 0.05¢ counts as agreement (no direction)

# Reference palette (dataviz skill, references/palette.md): blue, orange, aqua, then text and grid inks.
BLUE, ORANGE, AQUA = "#257de0", "#f47230", "#00b894"
INK, INK2, GRID = "#191919", "#666666", "#e6e6e6"


# ---------------------------------------------------------------------------------------------- loading
def load(pred_path, games_path, catalog):
    with gzip.open(pred_path, "rt", encoding="utf-8", newline="") as source:
        rows = list(csv.DictReader(source))
    P = {"game": np.array([int(r["gamePk"]) for r in rows]),
         "season": np.array([int(r["season"]) for r in rows]),
         "pa": np.array([int(r["pa_index"]) for r in rows]),
         "inning": np.array([int(r["inning"]) for r in rows]),
         "bottom": np.array([r["half"] == "bottom" for r in rows]),
         "outs": np.array([int(r["outs"]) for r in rows]),
         "bases": np.array([r["bases"] for r in rows]),
         "diff": np.array([int(r["score_diff"]) for r in rows]),
         "spread": np.array([float(r["spread"]) for r in rows]),
         "y": np.array([float(r["home_win"]) for r in rows]),
         "k": np.array([float(r["kalshi"]) for r in rows]),
         "m": np.array([float(r[MODEL]) for r in rows])}
    with games_path.open(encoding="utf-8", newline="") as source:
        G = {int(r["gamePk"]): r for r in csv.DictReader(source)}
    matches = json.loads((catalog / "mlb_schedule_matches.json").read_bytes())["matched"]
    teams = {}
    for match in matches:
        g = match["game"]
        teams.setdefault(g["gamePk"], (g["teams"]["home"]["team"]["name"], g["teams"]["away"]["team"]["name"],
                                       g["gameDate"]))
    P["p0"] = np.array([float(G[g]["pregame_mid"]) for g in P["game"]])
    games = []
    for pk, r in G.items():
        home, away, when = teams[pk]
        games.append({"game": pk, "season": int(r["season"]), "y": float(r["home_win"]),
                      "p0": float(r["pregame_mid"]), "home": home, "away": away, "when": when})
    P["home"] = np.array([teams[g][0] for g in P["game"]])
    P["away"] = np.array([teams[g][1] for g in P["game"]])
    return P, games


def final_records(catalog, seasons):
    """{(season, team): (wins, losses)} from the last final regular-season game of each team."""
    out = {}
    for season in seasons:
        schedule = json.loads((catalog / "raw" / f"mlb_schedule_{season}.json").read_bytes())
        last = {}
        for day in schedule["dates"]:
            for g in day["games"]:
                if g["gameType"] != "R" or g["status"]["abstractGameState"] != "Final":
                    continue
                for side in ("home", "away"):
                    name = g["teams"][side]["team"]["name"]
                    if name not in last or g["gameDate"] >= last[name][0]:
                        last[name] = (g["gameDate"], g["teams"][side]["leagueRecord"])
        for name, (_, rec) in last.items():
            out[(season, name)] = (rec["wins"], rec["losses"])
    return out


# ---------------------------------------------------------------------------------------------- helpers
def fmt_ci(t, digits=4, scale=1.0, sign=True):
    est, lo, hi = (scale * v for v in t)
    f = f"{{:{'+' if sign else ''}.{digits}f}}"
    return f"{f.format(est)} ({f.format(lo)}, {f.format(hi)})"


def mean_ci(x, mask, plan):
    mask = np.asarray(mask, float)
    return bootstrap_ratio(np.asarray(x, float) * mask, mask, plan)


def beta_ci(P, mask, plan):
    D, mask = P["m"] - P["k"], np.asarray(mask, float)
    return bootstrap_ratio(D * (P["y"] - P["k"]) * mask, D * D * mask, plan)


def gap_ci(P, mask, plan):
    err = (P["m"] - P["y"]) ** 2 - (P["k"] - P["y"]) ** 2
    return mean_ci(err, mask, plan)


def style(ax):
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color(INK2)
    ax.tick_params(colors=INK2, labelsize=9)
    ax.grid(color=GRID, lw=0.8)
    ax.set_axisbelow(True)


def pyplot():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams.update({"font.size": 10, "text.color": INK, "axes.labelcolor": INK, "axes.titlesize": 11})
    return plt


def logistic_fit(x, y):
    """Maximum-likelihood fit of P(y = 1) = 1 / (1 + exp(-(a + b x))) by Newton's method; returns (a, b), s.e."""
    X = np.column_stack([np.ones_like(x), x])
    coef = np.array([0.0, 1.0])
    for _ in range(50):
        p = 1 / (1 + np.exp(-X @ coef))
        H = X.T @ (X * (p * (1 - p))[:, None])
        step = np.linalg.solve(H, X.T @ (y - p))
        coef += step
        if np.abs(step).max() < 1e-12:
            break
    return coef, np.sqrt(np.diag(np.linalg.inv(H)))


# ---------------------------------------------------------------------------------------------- part A
def half_inning_slots(P):
    labels = [f"{'B' if b else 'T'}{i}" for i in range(1, 10) for b in (0, 1)] + ["X"]
    slot = np.where(P["inning"] >= 10, 18, 2 * (np.minimum(P["inning"], 9) - 1) + P["bottom"])
    return labels, slot


def part_a(P, plan, out):
    y = P["y"]
    forecasts = {"Kalshi": P["k"], "Model": P["m"], "Pregame price held fixed": P["p0"],
                 "Coin flip (50%)": np.full_like(y, 0.5)}
    labels, slot = half_inning_slots(P)
    by_slot = {name: [] for name in forecasts}
    gap_slot = []
    n_slot = []
    for s in range(len(labels)):
        mask = slot == s
        n_slot.append(int(mask.sum()))
        for name, f in forecasts.items():
            by_slot[name].append(float(((f[mask] - y[mask]) ** 2).mean()))
        gap_slot.append(gap_ci(P, mask, plan))

    plt = pyplot()
    fig, (ax, bx) = plt.subplots(2, 1, figsize=(10, 6.6), sharex=True, gridspec_kw={"height_ratios": [2.2, 1]})
    x = np.arange(len(labels))
    ax.axhline(0.25, color=INK2, lw=1, ls="--")
    ax.text(8.5, 0.2535, "coin flip (50%) scores 0.25 everywhere", color=INK2, fontsize=9, ha="center", va="bottom")
    ax.plot(x, by_slot["Pregame price held fixed"], color=AQUA, lw=2, marker="o", ms=5,
            label="Pregame price held fixed all game")
    ax.plot(x, by_slot["Kalshi"], color=ORANGE, lw=2, marker="o", ms=5, label="Kalshi")
    ax.plot(x, by_slot["Model"], color=BLUE, lw=2, marker="o", ms=4, ls=(0, (4, 2)), label="Markov chain with θ")
    ax.set_ylabel("Brier score (lower is better)")
    ax.set_ylim(0, 0.28)
    ax.legend(loc="lower left", frameon=False, fontsize=9)
    ax.set_title("Every plate appearance is scored against the same final result; the score falls as the game "
                 "resolves", loc="left")
    style(ax)
    est = np.array([g[0] for g in gap_slot]) * 1e4
    lo = np.array([g[1] for g in gap_slot]) * 1e4
    hi = np.array([g[2] for g in gap_slot]) * 1e4
    bx.axhline(0, color=INK2, lw=1)
    bx.errorbar(x, est, yerr=[est - lo, hi - est], fmt="o", ms=5, color=BLUE, ecolor=BLUE, elinewidth=1.2, capsize=0)
    bx.set_ylabel("Model − Kalshi\n(× 10⁻⁴)")
    bx.set_xticks(x, [lab.replace("T", "Top ").replace("B", "Bot ") if lab != "X" else "Extras" for lab in labels],
                  fontsize=8, rotation=45, ha="right")
    bx.set_xlabel("Half-inning of the plate appearance")
    bx.text(0.01, 0.95, "above 0: Kalshi better; bars: 95% game-bootstrap interval", transform=bx.transAxes,
            fontsize=8, color=INK2, va="top")
    style(bx)
    fig.tight_layout()
    fig.savefig(out / "A1_brier_by_half_inning.png", dpi=140)
    plt.close(fig)

    lines = ["## A. Scoring a probability that moves", "",
             f"{len(y):,} plate appearances. Each forecast made at the first pitch of a plate appearance is scored "
             "against the game's final result. Model = `earlier_theta`.", "",
             "![Brier score by half-inning](A1_brier_by_half_inning.png)", "",
             "### A1. Brier score by half-inning", "",
             "| Half-inning | PAs | Coin flip | Pregame held fixed | Kalshi | Model | Model − Kalshi (95% CI) |",
             "|---|---|---|---|---|---|---|"]
    for s, lab in enumerate(labels):
        lines.append(f"| {lab} | {n_slot[s]:,} | 0.2500 | {by_slot['Pregame price held fixed'][s]:.4f} | "
                     f"{by_slot['Kalshi'][s]:.4f} | {by_slot['Model'][s]:.4f} | {fmt_ci(gap_slot[s])} |")
    lines += ["", "T = top (away bats), B = bottom (home bats), X = extra innings. B9 contains only games in which "
              "the bottom of the 9th was played (home team behind or tied).", "",
              "### A2. Share of the pregame-only error removed by updating during the game", "",
              "Removed = 1 − Brier(forecast) / Brier(pregame price held fixed), on the same plate appearances.", "",
              "| Innings | PAs | Pregame held fixed | Kalshi | Model | Kalshi: removed | Model: removed |",
              "|---|---|---|---|---|---|---|"]
    table_a2 = []
    for name, lo_i, hi_i in INNING_GROUPS + [("all", 1, 99)]:
        mask = (P["inning"] >= lo_i) & (P["inning"] <= hi_i)
        b = {n: float(((f[mask] - y[mask]) ** 2).mean()) for n, f in forecasts.items()}
        row = {"innings": name, "pas": int(mask.sum()), "pregame": b["Pregame price held fixed"],
               "kalshi": b["Kalshi"], "model": b["Model"],
               "kalshi_removed": 1 - b["Kalshi"] / b["Pregame price held fixed"],
               "model_removed": 1 - b["Model"] / b["Pregame price held fixed"]}
        table_a2.append(row)
        lines.append(f"| {name} | {row['pas']:,} | {row['pregame']:.4f} | {row['kalshi']:.4f} | {row['model']:.4f} | "
                     f"{100 * row['kalshi_removed']:.1f}% | {100 * row['model_removed']:.1f}% |")
    summary = {"by_half_inning": {lab: {"pas": n_slot[s], **{n: by_slot[n][s] for n in by_slot},
                                        "gap": gap_slot[s]} for s, lab in enumerate(labels)},
               "removed": table_a2}
    return lines + [""], summary


# ---------------------------------------------------------------------------------------------- part B
def situations(P):
    D = P["m"] - P["k"]
    lean = np.sign(D)
    lead = np.sign(P["diff"])
    fav = np.sign(P["p0"] - 0.5)
    gap = np.abs(P["diff"])
    runners_on = P["bases"] != ""
    groups = [("All plate appearances", "all", np.ones_like(D, bool))]
    for name, lo, hi in INNING_GROUPS:
        groups.append(("Inning", name, (P["inning"] >= lo) & (P["inning"] <= hi)))
    groups += [("Score", "tied", gap == 0), ("Score", "lead of 1", gap == 1), ("Score", "lead of 2–3",
               (gap >= 2) & (gap <= 3)), ("Score", "lead of 4+", gap >= 4),
               ("Model leans toward", "the team ahead", (lead != 0) & (lean == lead)),
               ("Model leans toward", "the team behind", (lead != 0) & (lean == -lead)),
               ("Model leans toward", "the pregame favorite", (fav != 0) & (lean == fav)),
               ("Model leans toward", "the pregame underdog", (fav != 0) & (lean == -fav)),
               ("Compared with Kalshi, the model is", "more confident (further from 50%)",
                np.abs(P["m"] - 0.5) > np.abs(P["k"] - 0.5)),
               ("Compared with Kalshi, the model is", "less confident (closer to 50%)",
                np.abs(P["m"] - 0.5) <= np.abs(P["k"] - 0.5)),
               ("Size of disagreement", "under 2¢", np.abs(D) < 0.02),
               ("Size of disagreement", "2–5¢", (np.abs(D) >= 0.02) & (np.abs(D) < 0.05)),
               ("Size of disagreement", "5¢ or more", np.abs(D) >= 0.05),
               ("Size of disagreement", "model outside Kalshi's bid–ask", np.abs(D) > P["spread"] / 2),
               ("Runners", "bases empty", ~runners_on), ("Runners", "runners on", runners_on),
               ("Runners", "0 out, runner on 2nd", (P["outs"] == 0) & (P["bases"] == "2B")),
               ("Runners", "0 out, runners on 1st and 2nd", (P["outs"] == 0) & (P["bases"] == "1B|2B")),
               ("Runners", "0 out, bases loaded", (P["outs"] == 0) & (P["bases"] == "1B|2B|3B"))]
    return groups


def part_b(P, plan, out):
    D, y, k = P["m"] - P["k"], P["y"], P["k"]
    e = y - k
    closer = (P["m"] - y) ** 2 < (k - y) ** 2
    moved = np.abs(D) >= AGREE
    lines = ["## B. When the model goes against Kalshi", "",
             "D = model − Kalshi (toward the home team). At one plate appearance the model is *closer to the result* "
             "exactly when D points toward the team that won. β = Σ D·(Y − Kalshi) / Σ D² is the share of the "
             "disagreement that came true: 0 = outcomes landed on Kalshi's number on average, 1 = on the model's. "
             "The model's Brier score beats Kalshi's on a set of plate appearances exactly when β > ½.", "",
             f"|D| percentiles (¢): median {100 * np.median(np.abs(D)):.1f}, 75th "
             f"{100 * np.percentile(np.abs(D), 75):.1f}, 90th {100 * np.percentile(np.abs(D), 90):.1f}, "
             f"95th {100 * np.percentile(np.abs(D), 95):.1f}, 99th {100 * np.percentile(np.abs(D), 99):.1f}. "
             f"{(~moved).sum():,} plate appearances ({100 * (~moved).mean():.1f}%) have |D| < 0.05¢ and count as "
             "agreement.", ""]

    # B1: histogram of D by who was closer
    plt = pyplot()
    edges = np.arange(-8, 8.01, 0.5)
    dc = np.clip(100 * D, -7.99, 7.99)
    h_model, _ = np.histogram(dc[moved & closer], edges)
    h_kalshi, _ = np.histogram(dc[moved & ~closer], edges)
    fig, ax = plt.subplots(figsize=(9, 4.4))
    width = 0.5
    ax.bar(edges[:-1] + width / 2, h_model, width=width * 0.92, color=BLUE, label="model closer to the result")
    ax.bar(edges[:-1] + width / 2, h_kalshi, bottom=h_model, width=width * 0.92, color=ORANGE,
           label="Kalshi closer to the result", edgecolor="white", linewidth=1)
    ax.set_xlabel("Disagreement D = model − Kalshi, in ¢ toward the home team (end bins include everything beyond ±8¢)")
    ax.set_ylabel("Plate appearances")
    ax.set_title(f"The model is closer to the result at {100 * closer[moved].mean():.1f}% of the plate appearances "
                 "where it disagrees", loc="left")
    ax.legend(frameon=False, fontsize=9)
    style(ax)
    fig.tight_layout()
    fig.savefig(out / "B1_disagreement_histogram.png", dpi=140)
    plt.close(fig)

    lines += ["![Histogram of disagreements](B1_disagreement_histogram.png)", "",
              "### B1. Why \"% of the time the model was closer\" misleads", "",
              "If Kalshi's price were exactly right, a model that disagreed *at random* would still be \"closer\" "
              "about as often as the side it leans toward actually wins, which is set by Kalshi's price. The share "
              "below tracks the price level, not skill.", "",
              "| Kalshi P(home) | Model above Kalshi: PAs | model closer | Model below Kalshi: PAs | model closer |",
              "|---|---|---|---|---|"]
    for lo, hi in [(0, 0.2), (0.2, 0.4), (0.4, 0.6), (0.6, 0.8), (0.8, 1.01)]:
        band = moved & (k >= lo) & (k < hi)
        up, down = band & (D > 0), band & (D < 0)
        lines.append(f"| {lo:.1f}–{min(hi, 1):.1f} (mean {k[band].mean():.2f}) | {up.sum():,} | "
                     f"{100 * closer[up].mean():.1f}% | {down.sum():,} | {100 * closer[down].mean():.1f}% |")
    lines.append("")

    # B2: disagreement plot
    cents = np.array([-np.inf, -6, -4, -3, -2, -1.5, -1, -0.5, 0.5, 1, 1.5, 2, 3, 4, 6, np.inf]) / 100
    pts = []
    for lo, hi in zip(cents[:-1], cents[1:]):
        mask = (D >= lo) & (D < hi)
        xbar = float(D[mask].mean())
        ybar = mean_ci(e, mask, plan)
        pts.append({"lo": lo, "hi": hi, "pas": int(mask.sum()), "games": int(np.unique(P["game"][mask]).size),
                    "mean_D": xbar, "mean_outcome_minus_kalshi": ybar})
    fig, ax = plt.subplots(figsize=(7.6, 6.2))
    lim = 9.5
    xs = np.array([-lim, lim])
    ax.plot(xs, xs, color=BLUE, lw=1.5, label="model right on average (y = x)")
    ax.plot(xs, xs / 2, color=INK2, lw=1.2, ls="--", label="break-even: equal Brier scores (y = x/2)")
    ax.plot(xs, 0 * xs, color=ORANGE, lw=1.5, label="Kalshi right on average (y = 0)")
    X = np.array([100 * p["mean_D"] for p in pts])
    Y = np.array([100 * p["mean_outcome_minus_kalshi"][0] for p in pts])
    Lo = np.array([100 * p["mean_outcome_minus_kalshi"][1] for p in pts])
    Hi = np.array([100 * p["mean_outcome_minus_kalshi"][2] for p in pts])
    ax.errorbar(X, Y, yerr=[Y - Lo, Hi - Y], fmt="o", ms=7, color=INK, ecolor=INK2, elinewidth=1.2, capsize=0,
                markeredgecolor="white", markeredgewidth=1.5, zorder=3)
    ax.set_xlim(-lim, lim)
    ax.set_ylim(-lim, lim)
    ax.set_xlabel("Mean disagreement in the bin: model − Kalshi (¢)")
    ax.set_ylabel("Mean of (outcome − Kalshi) in the bin (¢)")
    ax.set_title("Where the model disagrees, outcomes land closer to Kalshi", loc="left")
    ax.legend(loc="lower right", frameon=False, fontsize=8.5)
    style(ax)
    fig.tight_layout()
    fig.savefig(out / "B2_disagreement_plot.png", dpi=140)
    plt.close(fig)

    lines += ["### B2. The disagreement plot", "",
              "Plate appearances are binned by D. In each bin: the mean D (x) and the mean of outcome − Kalshi (y), "
              "with a 95% game-bootstrap interval. Points on y = 0: Kalshi was right on average; on y = x: the "
              "model was; beyond the dashed line y = x/2: the model's Brier score beats Kalshi's in that bin.", "",
              "![Disagreement plot](B2_disagreement_plot.png)", "",
              "| D bin (¢) | PAs | Games | Mean D (¢) | Mean outcome − Kalshi (¢, 95% CI) |", "|---|---|---|---|---|"]
    for p in pts:
        lo = "−∞" if np.isinf(p["lo"]) else f"{100 * p['lo']:+g}"
        hi = "+∞" if np.isinf(p["hi"]) else f"{100 * p['hi']:+g}"
        lines.append(f"| {lo} to {hi} | {p['pas']:,} | {p['games']:,} | {100 * p['mean_D']:+.2f} | "
                     f"{fmt_ci(p['mean_outcome_minus_kalshi'], 2, 100)} |")
    lines.append("")

    # B3: situations
    lines += ["### B3. By situation", "",
              "The groups were fixed before looking at their results, except that a first look had already seen "
              "all plate appearances, tied scores, extra innings, and leaning toward the team ahead or behind. "
              "With about 25 groups, one or two will look significant at 95% by chance, so a group counts as "
              "\"model ahead\" only if β > ½ in 2025 **and** in 2026 (that is, its Brier score is lower in each season). Share = share of all scored plate "
              "appearances; |D| = mean absolute disagreement.", "",
              "| Group | Share | Mean \\|D\\| (¢) | β 2025 | β 2026 | β both seasons (95% CI) | Brier gap, model − Kalshi (95% CI) | Reading |",
              "|---|---|---|---|---|---|---|---|"]
    rows, family_prev = [], None
    for family, name, mask in situations(P):
        b25 = disagreement_share(P["m"][mask & (P["season"] == 2025)], k[mask & (P["season"] == 2025)],
                                 y[mask & (P["season"] == 2025)])
        b26 = disagreement_share(P["m"][mask & (P["season"] == 2026)], k[mask & (P["season"] == 2026)],
                                 y[mask & (P["season"] == 2026)])
        b_all, g_all = beta_ci(P, mask, plan), gap_ci(P, mask, plan)
        if b25 > 0.5 and b26 > 0.5:
            reading = "**model ahead in both seasons**"
        elif b25 <= 0.5 and b26 <= 0.5:
            reading = "Kalshi ahead in both seasons"
        else:
            reading = "seasons disagree"
        label = name if family == family_prev or family == "All plate appearances" else f"{family}: {name}"
        family_prev = family
        rows.append({"family": family, "group": name, "pas": int(mask.sum()), "share": float(mask.mean()),
                     "mean_abs_D": float(np.abs(D[mask]).mean()), "beta_2025": b25, "beta_2026": b26,
                     "beta": b_all, "gap": g_all, "reading": reading})
        lines.append(f"| {label if family != 'All plate appearances' else '**All plate appearances**'} | "
                     f"{100 * mask.mean():.1f}% | {100 * np.abs(D[mask]).mean():.2f} | {b25:+.2f} | {b26:+.2f} | "
                     f"{fmt_ci(b_all, 2)} | {fmt_ci(g_all)} | {reading} |")
    lines.append("")

    # B4: acting on it
    sgn = np.sign(D)
    gain_mid = sgn * e
    gain_cross = gain_mid - P["spread"] / 2
    lines += ["### B4. If you had acted on it (before fees; an illustration, not a backtest)", "",
              "Rule: at every scored plate appearance where the model disagrees, buy one $1 contract on the side "
              "the model favors (home YES when D > 0, home NO when D < 0). Gain per contract = outcome − price. "
              "\"At the midpoint\" uses Kalshi's midpoint; \"paying half the spread\" buys at the ask. Caveats: "
              "prices are the closing bid and ask of 1-minute candles, not executable quotes; the many plate "
              "appearances of one game are one bet repeated, not independent bets (the intervals resample games).",
              "",
              "| Disagreement | Trades | Games | Mean \\|D\\| (¢) | Gain at the midpoint (¢, 95% CI) | Gain paying half the spread (¢, 95% CI) |",
              "|---|---|---|---|---|---|"]
    trades = []
    for name, mask in [("all (\\|D\\| ≥ 0.05¢)", moved), ("under 2¢", moved & (np.abs(D) < 0.02)),
                       ("2–5¢", (np.abs(D) >= 0.02) & (np.abs(D) < 0.05)), ("5¢ or more", np.abs(D) >= 0.05),
                       ("model outside Kalshi's bid–ask", moved & (np.abs(D) > P["spread"] / 2))]:
        mid, cross = mean_ci(gain_mid, mask, plan), mean_ci(gain_cross, mask, plan)
        trades.append({"group": name, "trades": int(mask.sum()), "games": int(np.unique(P["game"][mask]).size),
                       "mean_abs_D": float(np.abs(D[mask]).mean()), "gain_mid": mid, "gain_half_spread": cross})
        lines.append(f"| {name} | {mask.sum():,} | {trades[-1]['games']:,} | {100 * np.abs(D[mask]).mean():.2f} | "
                     f"{fmt_ci(mid, 2, 100)} | {fmt_ci(cross, 2, 100)} |")
    lines += ["", "Mean |D| is what the model expects to gain per contract if it were right; compare it with the "
              "realized gain at the midpoint.", ""]
    summary = {"abs_D_percentiles_cents": {q: float(100 * np.percentile(np.abs(D), q)) for q in (50, 75, 90, 95, 99)},
               "share_model_closer": float(closer[moved].mean()), "bins": pts, "situations": rows, "trades": trades}
    return lines, summary


# ---------------------------------------------------------------------------------------------- part C
def team_games(games):
    """Two rows per game: one from each team's side."""
    out = []
    for g in games:
        out.append({**g, "team": g["home"], "opp": g["away"], "won": g["y"], "p": g["p0"], "is_home": True})
        out.append({**g, "team": g["away"], "opp": g["home"], "won": 1 - g["y"], "p": 1 - g["p0"], "is_home": False})
    return out


def selection_luck(games, season, reps, rng):
    """Draw every game's result from Kalshi's pregame price; how far does the best (worst) record beat its prices?"""
    gs = [g for g in games if g["season"] == season]
    names = sorted({g["home"] for g in gs} | {g["away"] for g in gs})
    idx = {n: i for i, n in enumerate(names)}
    h = np.array([idx[g["home"]] for g in gs])
    a = np.array([idx[g["away"]] for g in gs])
    p = np.array([g["p0"] for g in gs])
    T = len(names)
    H = np.zeros((len(gs), T))
    A = np.zeros((len(gs), T))
    H[np.arange(len(gs)), h] = 1
    A[np.arange(len(gs)), a] = 1
    n = H.sum(0) + A.sum(0)
    expected = p @ H + (1 - p) @ A
    best, worst = [], []
    for _ in range(reps // 200):
        Y = (rng.random((200, len(gs))) < p).astype(float)
        wins = Y @ H + (1 - Y) @ A
        pct = wins / n
        above = wins - expected
        best.append(above[np.arange(200), pct.argmax(1)])
        worst.append(above[np.arange(200), pct.argmin(1)])
    return np.concatenate(best), np.concatenate(worst)


def persistence_luck(games, reps, rng, thresholds=(1.5, 2.0)):
    """Share of luck-alone draws of both seasons in which at least one team is >= t luck standard deviations
    off its prices in the same direction in both seasons."""
    names = sorted({g["home"] for g in games} | {g["away"] for g in games})
    idx = {n: i for i, n in enumerate(names)}
    z = {}
    for season in (2025, 2026):
        gs = [g for g in games if g["season"] == season]
        p = np.array([g["p0"] for g in gs])
        H = np.zeros((len(gs), len(names)))
        A = np.zeros((len(gs), len(names)))
        H[np.arange(len(gs)), [idx[g["home"]] for g in gs]] = 1
        A[np.arange(len(gs)), [idx[g["away"]] for g in gs]] = 1
        expected = p @ H + (1 - p) @ A
        sd = np.sqrt((p * (1 - p)) @ (H + A))
        draws = []
        for _ in range(reps // 200):
            Y = (rng.random((200, len(gs))) < p).astype(float)
            draws.append((Y @ H + (1 - Y) @ A - expected) / sd)
        z[season] = np.concatenate(draws)
    return {t: float((((z[2025] >= t) & (z[2026] >= t)) | ((z[2025] <= -t) & (z[2026] <= -t))).any(1).mean())
            for t in thresholds}


def part_c(P, games, records, plan, out, reps, seed):
    tg = team_games(games)
    lines = ["## C. Teams", "",
             "θ starts every game at Kalshi's pregame price, so the model can misjudge a team in two ways: (i) it "
             "inherits the pregame price, and (ii) during games the chain moves differently from the market. "
             "C1–C2 are about (i); C3 separates the two for three teams. *Wins above expectation* = Σ (won − "
             "pregame price) over a team's evaluated games; its luck standard deviation is √Σ p(1 − p).", ""]

    # C1: all team-seasons
    stats = defaultdict(lambda: {"games": 0, "wins": 0.0, "expected": 0.0, "var": 0.0})
    for r in tg:
        s = stats[(r["season"], r["team"])]
        s["games"] += 1
        s["wins"] += r["won"]
        s["expected"] += r["p"]
        s["var"] += r["p"] * (1 - r["p"])
    # Brier of model and Kalshi on each team's plate appearances (symmetric in home/away, so one number per game)
    err_m, err_k = (P["m"] - P["y"]) ** 2, (P["k"] - P["y"]) ** 2
    brier = defaultdict(lambda: [0.0, 0.0, 0])
    for side in ("home", "away"):
        keys = list(zip(P["season"].tolist(), P[side].tolist()))
        for key, em, ek in zip(keys, err_m, err_k):
            b = brier[key]
            b[0] += em
            b[1] += ek
            b[2] += 1
    table = []
    for (season, team), s in stats.items():
        w, l = records.get((season, team), (None, None))
        bm, bk, nb = brier[(season, team)]
        table.append({"season": season, "team": team, "final_wins": w, "final_losses": l,
                      "evaluated_games": s["games"], "wins": int(s["wins"]),
                      "win_pct": round(s["wins"] / s["games"], 4),
                      "mean_pregame_price": round(s["expected"] / s["games"], 4),
                      "expected_wins": round(s["expected"], 2), "wins_above_expectation": round(s["wins"] - s["expected"], 2),
                      "luck_sd": round(np.sqrt(s["var"]), 2), "z": round((s["wins"] - s["expected"]) / np.sqrt(s["var"]), 2),
                      "kalshi_brier": round(bk / nb, 5), "model_brier": round(bm / nb, 5),
                      "model_minus_kalshi": round((bm - bk) / nb, 5)})
    table.sort(key=lambda r: (r["season"], -r["win_pct"]))
    write_csv(out / "team_seasons.csv", table, list(table[0]))
    assert sum(r["evaluated_games"] for r in table) == 2 * len(games)
    assert abs(sum(s["wins"] - s["expected"] for s in stats.values())) < 1e-6

    rng = np.random.default_rng(seed)
    luck = {}
    lines += ["### C1. Wins above Kalshi's pregame expectation, all 60 team-seasons", "",
              "Full table: [team_seasons.csv](team_seasons.csv).", "",
              "![Wins above expectation](C1_team_seasons.png)", "",
              "**Selection on outcome.** The team with the best record is partly the luckiest team, so it beats its "
              f"prices even if every price is right. To measure how much, every game's result was redrawn from "
              f"Kalshi's pregame price {reps:,} times; each time the best and worst records were found and their wins "
              "above expectation recorded.", "",
              "| Season | Team | Record (evaluated games) | Wins above expectation | z | Luck alone: mean (95th pct.) | Share of luck-alone draws at least this extreme |",
              "|---|---|---|---|---|---|---|"]
    for season in (2025, 2026):
        best, worst = selection_luck(games, season, reps, rng)
        rows = [r for r in table if r["season"] == season]
        top, bottom = rows[0], rows[-1]
        luck[season] = {"best_team": top["team"], "best_observed": top["wins_above_expectation"],
                        "best_luck_mean": float(best.mean()), "best_luck_p95": float(np.percentile(best, 95)),
                        "best_share_as_extreme": float((best >= top["wins_above_expectation"]).mean()),
                        "worst_team": bottom["team"], "worst_observed": bottom["wins_above_expectation"],
                        "worst_luck_mean": float(worst.mean()), "worst_luck_p5": float(np.percentile(worst, 5)),
                        "worst_share_as_extreme": float((worst <= bottom["wins_above_expectation"]).mean())}
        L = luck[season]
        lines.append(f"| {season} | {top['team']} (best) | {top['wins']}–{top['evaluated_games'] - top['wins']} | "
                     f"{top['wins_above_expectation']:+.1f} | {top['z']:+.2f} | {L['best_luck_mean']:+.1f} "
                     f"({L['best_luck_p95']:+.1f}) | {100 * L['best_share_as_extreme']:.1f}% |")
        lines.append(f"| {season} | {bottom['team']} (worst) | {bottom['wins']}–"
                     f"{bottom['evaluated_games'] - bottom['wins']} | {bottom['wins_above_expectation']:+.1f} | "
                     f"{bottom['z']:+.2f} | {L['worst_luck_mean']:+.1f} (5th pct. {L['worst_luck_p5']:+.1f}) | "
                     f"{100 * L['worst_share_as_extreme']:.1f}% |")
    lines += ["", "For the worst team, \"at least this extreme\" means as far or further below expectation.", ""]

    plt = pyplot()
    colors = dict(zip(CASE_TEAMS, (BLUE, ORANGE, AQUA)))
    fig, ax = plt.subplots(figsize=(8.6, 5.6))
    sd = np.mean([r["luck_sd"] for r in table])
    ax.axhspan(-2 * sd, 2 * sd, color="#f2f2f2", zorder=0)
    ax.axhline(0, color=INK2, lw=1)
    ax.text(0.285, -2 * sd - 0.4, f"gray band: ±2 standard deviations of luck (about ±{2 * sd:.0f} wins)", fontsize=8,
            color=INK2, va="top")
    others = [r for r in table if r["team"] not in CASE_TEAMS]
    ax.scatter([r["win_pct"] for r in others], [r["wins_above_expectation"] for r in others], s=36, color="#b5b5b5",
               edgecolor="white", linewidth=1, label="other team-seasons", zorder=2)
    for team, ab in CASE_TEAMS.items():
        mine = [r for r in table if r["team"] == team]
        ax.scatter([r["win_pct"] for r in mine], [r["wins_above_expectation"] for r in mine], s=64,
                   color=colors[team], edgecolor="white", linewidth=1.5, zorder=3, label=team)
        for r in mine:
            ax.annotate(f"{ab} {r['season']}", (r["win_pct"], r["wins_above_expectation"]), xytext=(6, 4),
                        textcoords="offset points", fontsize=8, color=INK)
    ax.set_xlabel("Win share in evaluated games")
    ax.set_ylabel("Wins above Kalshi's pregame expectation")
    ax.set_title("Teams that won more than priced also have better records, partly by construction", loc="left")
    ax.legend(frameon=False, fontsize=8, loc="lower right")
    style(ax)
    fig.tight_layout()
    fig.savefig(out / "C1_team_seasons.png", dpi=140)
    plt.close(fig)

    # C2: tests that do not pick teams by their results
    p0 = np.array([g["p0"] for g in games])
    yg = np.array([g["y"] for g in games])
    fav_p = np.maximum(p0, 1 - p0)
    fav_won = np.where(p0 >= 0.5, yg, 1 - yg)
    even = p0 == 0.5
    coef, se = logistic_fit(np.log(p0 / (1 - p0)), yg)
    lines += ["### C2. Tests that do not pick teams by their results", "",
              "**(a) Do pregame favorites win as often as priced?** All evaluated games, from the favorite's side "
              f"({even.sum()} games priced exactly 50% left out).", "",
              "| Favorite's pregame price | Games | Mean price | Favorite won (± s.e.) |", "|---|---|---|---|"]
    calib = []
    for lo, hi in [(0.5, 0.55), (0.55, 0.6), (0.6, 0.65), (0.65, 0.7), (0.7, 1.0)]:
        mask = ~even & (fav_p >= lo) & (fav_p < hi) if lo > 0.5 else ~even & (fav_p > lo) & (fav_p < hi)
        wr = fav_won[mask].mean()
        calib.append({"lo": lo, "hi": hi, "games": int(mask.sum()), "mean_price": float(fav_p[mask].mean()),
                      "won": float(wr)})
        lines.append(f"| {lo:.2f}–{hi:.2f} | {mask.sum():,} | {fav_p[mask].mean():.3f} | {wr:.3f} ± "
                     f"{np.sqrt(wr * (1 - wr) / mask.sum()):.3f} |")
    lines += ["", "Logistic recalibration over all games: P(home win) = 1 / (1 + e^−(a + b·logit p₀)), with "
              "logit p₀ = log(p₀ / (1 − p₀)). A slope b above 1 would mean prices sit too close to 50% (favorites "
              "underpriced); below 1, too far from it. "
              f"Fit: a = {coef[0]:+.3f} (s.e. {se[0]:.3f}), b = {coef[1]:.3f} (s.e. {se[1]:.3f}).", ""]

    by_team = {(r["season"], r["team"]): r for r in table}
    names = sorted({r["team"] for r in table})
    x25 = np.array([by_team[(2025, n)]["wins_above_expectation"] for n in names])
    x26 = np.array([by_team[(2026, n)]["wins_above_expectation"] for n in names])
    r_teams = float(np.corrcoef(x25, x26)[0, 1])
    z = np.arctanh(r_teams)
    r_lo, r_hi = np.tanh(z - 1.96 / np.sqrt(len(names) - 3)), np.tanh(z + 1.96 / np.sqrt(len(names) - 3))
    both = [n for n in names if abs(by_team[(2025, n)]["z"]) >= 1.5 and abs(by_team[(2026, n)]["z"]) >= 1.5
            and np.sign(by_team[(2025, n)]["z"]) == np.sign(by_team[(2026, n)]["z"])]
    chance = persistence_luck(games, reps, rng)
    lines += [f"**(b) Do the same teams beat (or miss) their prices in both seasons?** Correlation of wins above "
              f"expectation, 2025 vs 2026, over the 30 teams: r = {r_teams:+.2f} (95% CI {r_lo:+.2f} to "
              f"{r_hi:+.2f}). Teams at least 1.5 luck standard deviations off in the same direction both seasons: "
              + (", ".join(f"{n} ({by_team[(2025, n)]['wins_above_expectation']:+.1f}, "
                           f"{by_team[(2026, n)]['wins_above_expectation']:+.1f})" for n in both) or "none") + ". "
              f"With 30 teams, luck alone produces at least one team this far off in the same direction both seasons "
              f"in {100 * chance[1.5]:.0f}% of draws, and at least one team 2 standard deviations off both seasons "
              f"in {100 * chance[2.0]:.0f}% (prices taken as true; {reps:,} draws of both seasons).", ""]

    # C3: three teams
    lines += ["### C3. Case study: Milwaukee (best record both seasons), Texas (about .500), Colorado (worst)", "",
              "![Cumulative wins above expectation](C3_cumulative.png)", ""]
    fig, axes = plt.subplots(1, 2, figsize=(11, 4.6), sharey=True)
    band_diff = 0.0
    for ax, season in zip(axes, (2025, 2026)):
        paths = {}
        for team in CASE_TEAMS:
            mine = sorted((r for r in tg if r["team"] == team and r["season"] == season),
                          key=lambda r: (r["when"], r["game"]))
            paths[team] = (np.cumsum([r["won"] - r["p"] for r in mine]),
                           2 * np.sqrt(np.cumsum([r["p"] * (1 - r["p"]) for r in mine])))
        longest = max(len(v[0]) for v in paths.values())
        var_per_game = np.mean([r["p"] * (1 - r["p"]) for r in tg if r["team"] in CASE_TEAMS and r["season"] == season])
        n = np.arange(1, longest + 1)
        band = 2 * np.sqrt(var_per_game * n)
        for v in paths.values():
            band_diff = max(band_diff, float(np.abs(v[1] - band[:len(v[1])]).max()))
        ax.fill_between(n, -band, band, color="#f2f2f2", zorder=0)
        ax.axhline(0, color=INK2, lw=1)
        ends = sorted((path[-1], team) for team, (path, _) in paths.items())
        label_y = [ends[0][0]]
        for value, _ in ends[1:]:
            label_y.append(max(value, label_y[-1] + 1.4))
        label_at = {team: y for (_, team), y in zip(ends, label_y)}
        for team, (path, _) in paths.items():
            ax.plot(np.arange(1, len(path) + 1), path, color=colors[team], lw=2, label=team)
            ax.text(len(path) + 2, label_at[team], CASE_TEAMS[team], color=INK, fontsize=9, va="center")
        ax.set_title(str(season), loc="left")
        ax.set_xlabel("Team's evaluated games, in date order")
        ax.set_xlim(0, longest + 14)
        style(ax)
    axes[0].set_ylabel("Cumulative wins above pregame expectation")
    axes[0].legend(frameon=False, fontsize=8, loc="upper left")
    fig.suptitle("Gray band: ±2 standard deviations of luck. If the prices were right, each line would be a random "
                 "walk centered on zero", x=0.01, ha="left", fontsize=10, color=INK)
    fig.tight_layout()
    fig.savefig(out / "C3_cumulative.png", dpi=140)
    plt.close(fig)
    lines += [f"Gray band: ±2 standard deviations of luck, 2·√(n · average p(1 − p)) over the three teams' games "
              f"(each team's own band differs from it by at most {band_diff:.1f} wins).", ""]

    case = {}
    lines += ["**C4. Forecasts for the team during the game.** Every forecast is turned to P(this team wins). "
              "Actual = share of these plate appearances in games the team won (each game weighted by its scored "
              "plate appearances, like the forecasts). First pitch uses each game's pregame price, so model = "
              "Kalshi there by construction.", "",
              "| Team | Innings | PAs | Games | Actual | Kalshi | Model | Model − Kalshi (¢) | Brier gap, model − Kalshi (95% CI) |",
              "|---|---|---|---|---|---|---|---|---|"]
    for team, ab in CASE_TEAMS.items():
        mine = (P["home"] == team) | (P["away"] == team)
        is_home = P["home"] == team
        mt = np.where(is_home, P["m"], 1 - P["m"])
        kt = np.where(is_home, P["k"], 1 - P["k"])
        yt = np.where(is_home, P["y"], 1 - P["y"])
        rows = []
        first = mine & (P["pa"] == 0)
        rows.append(("first pitch", first))
        for name, lo, hi in INNING_GROUPS:
            rows.append((name, mine & (P["inning"] >= lo) & (P["inning"] <= hi)))
        rows.append(("all", mine))
        case[team] = {"by_innings": [], "beta": beta_ci(P, mine, plan)}
        for name, mask in rows:
            g = gap_ci(P, mask, plan)
            entry = {"innings": name, "pas": int(mask.sum()), "games": int(np.unique(P["game"][mask]).size),
                     "actual": float(yt[mask].mean()), "kalshi": float(kt[mask].mean()), "model": float(mt[mask].mean()),
                     "gap": g}
            case[team]["by_innings"].append(entry)
            lines.append(f"| {ab} | {name} | {entry['pas']:,} | {entry['games']} | {entry['actual']:.3f} | "
                         f"{entry['kalshi']:.3f} | {entry['model']:.3f} | {100 * (entry['model'] - entry['kalshi']):+.2f} | "
                         f"{fmt_ci(g)} |")
    lines += ["", "Share of the model's disagreement that came true in each team's games (β, 95% CI): "
              + "; ".join(f"{ab} {fmt_ci(case[t]['beta'], 2)}" for t, ab in CASE_TEAMS.items()) + ".", ""]

    # C5: late-game leads
    first_late = {}
    order = np.lexsort((P["pa"], P["game"]))
    for i in order:
        if P["inning"][i] >= 7 and P["game"][i] not in first_late:
            first_late[P["game"][i]] = i
    lines += ["**C5. Holding leads and coming back.** The game's first scored plate appearance from the 7th inning "
              "on; the team's lead at that moment; how often it won, against the average forecast then. ± is one "
              "standard error.", "",
              "| Team | Situation | Games | Won (± s.e.) | Kalshi | Model |", "|---|---|---|---|---|---|"]
    late = {}
    for team, ab in list(CASE_TEAMS.items()) + [("all teams", "All teams (both sides of every game)")]:
        recs = []
        for g, i in first_late.items():
            for side, sign in (("home", 1), ("away", -1)):
                if team != "all teams" and P[side][i] != team:
                    continue
                lead = sign * P["diff"][i]
                flip = (lambda v: v) if sign == 1 else (lambda v: 1 - v)
                recs.append((np.sign(lead), flip(P["y"][i]), flip(P["k"][i]), flip(P["m"][i])))
        recs = np.array(recs)
        late[team] = {}
        for code, name in ((1, "ahead"), (0, "tied"), (-1, "behind")):
            sel = recs[recs[:, 0] == code]
            wr = sel[:, 1].mean()
            late[team][name] = {"games": int(len(sel)), "won": float(wr), "kalshi": float(sel[:, 2].mean()),
                                "model": float(sel[:, 3].mean())}
            lines.append(f"| {ab} | {name} | {len(sel)} | {wr:.3f} ± {np.sqrt(wr * (1 - wr) / len(sel)):.3f} | "
                         f"{sel[:, 2].mean():.3f} | {sel[:, 3].mean():.3f} |")
    lines.append("")

    summary = {"luck": luck, "favorite_calibration": calib,
               "recalibration": {"a": float(coef[0]), "a_se": float(se[0]), "b": float(coef[1]), "b_se": float(se[1])},
               "persistence_r": r_teams, "persistence_ci": [float(r_lo), float(r_hi)], "persistent_teams": both,
               "persistence_luck_share": chance,
               "case": case, "late": late}
    return lines, summary


# ---------------------------------------------------------------------------------------------- main
def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--predictions", type=Path, default=Path("results/evaluation/predictions_by_pa.csv.gz"))
    parser.add_argument("--games", type=Path, default=Path("results/evaluation/games.csv"))
    parser.add_argument("--evaluation-summary", type=Path, default=Path("results/evaluation/summary.json"))
    parser.add_argument("--catalog", type=Path, default=Path("data/catalog"))
    parser.add_argument("--out", type=Path, default=Path("results/disagreement"))
    parser.add_argument("--boot", type=int, default=1000)
    parser.add_argument("--reps", type=int, default=2000)
    parser.add_argument("--seed", type=int, default=2026)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)

    P, games = load(args.predictions, args.games, args.catalog)
    records = final_records(args.catalog, (2025, 2026))
    plan = game_bootstrap(P["game"], n_boot=args.boot, seed=0)

    # Consistency checks against the evaluation outputs
    gap = float(((P["m"] - P["y"]) ** 2 - (P["k"] - P["y"]) ** 2).mean())
    expected = json.loads(args.evaluation_summary.read_bytes())["all"][MODEL]["brier_minus_kalshi"]
    assert abs(gap - expected) < 1e-9, (gap, expected)
    first = P["pa"] == 0
    assert first.sum() == len(games) and np.abs(P["m"][first] - P["p0"][first]).max() < 1e-3

    report = ["# When the model and Kalshi disagree, and a team case study", "",
              "Generated by `python -m scripts.disagreement` from committed files only. Model = `earlier_theta` "
              "(league-wide chain trained on strictly earlier seasons, started at Kalshi's pregame price). "
              "Intervals resample whole games (1,000 draws). Explanation and conclusions: "
              "docs/model_and_results.md, sections 10 and 11.", "",
              f"Checks: overall Brier gap {gap:+.6f} equals results/evaluation/summary.json; at the first plate "
              "appearance of all 4,291 games the model equals the pregame price within 0.001.", ""]
    summary = {}
    for name, part in (("A", lambda: part_a(P, plan, args.out)), ("B", lambda: part_b(P, plan, args.out)),
                       ("C", lambda: part_c(P, games, records, plan, args.out, args.reps, args.seed))):
        lines, summary[name] = part()
        report += lines
        print(f"Part {name} done", flush=True)
    (args.out / "DISAGREEMENT.md").write_text("\n".join(report) + "\n", encoding="utf-8")
    (args.out / "summary.json").write_text(json.dumps(summary, indent=1, default=float) + "\n")
    print(f"Wrote {args.out / 'DISAGREEMENT.md'}")


if __name__ == "__main__":
    main()

"""Monte Carlo simulation of the Markov chain, and validation against held-out games.

Part A runs offline from the committed 2023-26 count matrix. It checks the exact win-probability
recursion (src/mlb_kalshi/model.py) against simulated games played one plate appearance at a time.

Parts B-E need collected data. They fit the matrix on the training seasons only (default 2023-24),
then compare multi-step path statistics with games the matrix never saw (default 2025-26):

  B. Half-inning statistics from 0 outs, bases empty: runs, plate appearances, how often a runner
     reaches third base, and others. Exact (absorbing-chain formulas), simulated, and observed.
  C. Runs from each of the 24 base/out states to the end of the half-inning: exact vs observed.
  D. Runs per half-inning by inning: the model says every inning is the same; the data says not.
  E. Whole games, each simulated with its own pregame θ: home win rate, extra innings, walk-offs,
     margins, and runs per game, compared with the same games' actual results.

    python -m scripts.simulate --out results/simulation
    python -m scripts.simulate --train data_local/train2023_2024/training/transitions.csv \
        --validate data_local/seasons2025_2026/training/transitions.csv \
        --eval-batch data_local/seasons2025_2026 --out results/simulation
"""

import argparse
import csv
import json
from pathlib import Path

import numpy as np

from src.mlb_kalshi.kalshi import write_csv
from src.mlb_kalshi.model import (EMPTY, END, RUNNER_ON_2B, WinModel, counts_from_export, normalize,
                                  read_transitions, run_expectancy, solve_theta, theta_grid,
                                  transition_counts)
from src.mlb_kalshi.path_stats import (exact_by_state, exact_half_inning, observed_by_state,
                                       observed_half_innings, observed_stats, simulated_half_inning)
from src.mlb_kalshi.simulate import cumulative, games, half_innings, samplers, win_rate

COMMITTED = Path("results/baselines/transitions_with_runs_2023-26.csv")
BASES = ["___", "1__", "_2_", "12_", "__3", "1_3", "_23", "123"]

SITUATIONS = [  # (label, theta, situation)
    ("First pitch, even teams", 0.0, {}),
    ("First pitch, 60% favorite at home", 0.0574, {}),
    ("First pitch, BAL at LAD example (71.5%)", 0.129, {}),
    ("First pitch, away team favored", -0.2, {}),
    ("Top 3, 1 out, empty, home down 1 (BAL at LAD)", 0.129, dict(inning=3, half="top", outs=1, home=0, away=1)),
    ("Bottom 5, 2 out, runner on 1st, home down 3 (BAL at LAD)", 0.129,
     dict(inning=5, half="bottom", outs=2, bases="1B", home=1, away=4)),
    ("Top 7, 0 out, empty, tied", 0.0574, dict(inning=7, half="top", home=2, away=2)),
    ("Bottom 9, 1 out, runner on 2nd, home down 1", 0.0, dict(inning=9, half="bottom", outs=1, bases="2B",
                                                             home=3, away=4)),
    ("Bottom 9, 2 out, runners on 1st and 3rd, home down 1 (BAL at LAD)", 0.129,
     dict(inning=9, half="bottom", outs=2, bases="1B|3B", home=4, away=5)),
    ("Top 10, 0 out, runner on 2nd, tied", 0.0, dict(inning=10, half="top", bases="2B", home=3, away=3)),
]

HALF_STATS = [("mean_runs", "Runs scored", "{:.3f}"), ("p_runs_0", "P(0 runs)", "{:.3f}"),
              ("p_runs_1", "P(exactly 1 run)", "{:.3f}"), ("p_runs_2", "P(exactly 2 runs)", "{:.3f}"),
              ("p_runs_3", "P(exactly 3 runs)", "{:.3f}"), ("p_runs_4plus", "P(4 or more runs)", "{:.3f}"),
              ("mean_pas", "Plate appearances", "{:.3f}"),
              ("p_reached_third", "P(a runner reaches 3rd base)", "{:.3f}"),
              ("mean_pas_with_runner_on_third", "Plate appearances that start with a runner on 3rd", "{:.3f}"),
              ("p_scoring_position", "P(a runner reaches 2nd or 3rd)", "{:.3f}"),
              ("p_third_fewer_than_2_outs", "P(a runner on 3rd with fewer than 2 outs)", "{:.3f}")]


def state_name(s):
    return f"{s // 8} out, {BASES[s % 8]}"


def part_a(M, RE, n, rng):
    rows, lines = [], ["## A. Exact recursion vs simulation (2023-26 matrix)", "",
                       f"Each row simulates {n:,} games forward from the situation, one plate appearance at a time, "
                       "and compares the home win rate with the exact recursion. z = (simulated − exact) / standard "
                       "error. |z| below 2 is what chance alone produces about 95% of the time.", "",
                       "| Situation | θ | Exact | Simulated | Std. error | z |", "|---|---|---|---|---|---|"]
    models = {}
    for label, theta, sit in SITUATIONS:
        model = models.setdefault(theta, WinModel(M, theta, RE))
        exact = model.win_prob(sit.get("inning", 1), sit.get("half", "top"), sit.get("outs", 0),
                               sit.get("bases", ""), sit.get("home", 0) - sit.get("away", 0))
        p, se = win_rate(M, theta, RE, n, rng, **sit)
        z = (p - exact) / se
        rows.append({"situation": label, "theta": theta, "exact": round(exact, 5), "simulated": round(p, 5),
                     "std_error": round(se, 5), "z": round(z, 2), "games": n})
        lines.append(f"| {label} | {theta:+.3f} | {exact:.4f} | {p:.4f} | {se:.4f} | {z:+.2f} |")
    worst = max(abs(r["z"]) for r in rows)
    verdict = ("No difference reaches 3 standard errors, so the recursion and the simulation agree. With "
               f"{len(rows)} comparisons, one |z| near 2 is what chance alone produces."
               if worst < 3 else "At least one difference exceeds 3 standard errors: check the recursion.")
    lines += ["", f"Largest |z|: {worst:.2f}. {verdict}", ""]
    return rows, lines


def compare_table(names, exact, simulated, observed, n_obs):
    lines = [f"| Statistic | Exact (chain) | Simulated | Observed, held out (n = {n_obs:,}) | Obs − exact | z |",
             "|---|---|---|---|---|---|"]
    rows = []
    for key, label, fmt in names:
        mean, se = observed[key]
        z = (mean - exact[key]) / se if se > 0 else float("nan")
        rows.append({"statistic": key, "exact": exact[key], "simulated": simulated[key], "observed": mean,
                     "observed_se": se, "z": z})
        lines.append(f"| {label} | {fmt.format(exact[key])} | {fmt.format(simulated[key])} | "
                     f"{fmt.format(mean)} ± {se:.3f} | {mean - exact[key]:+.3f} | "
                     f"{'—' if se == 0 else f'{z:+.1f}'} |")
    return rows, lines


def game_table(rows, theta_by_game, M, RE, reps, rng):
    """Simulate every evaluation game `reps` times with its own θ; summarize vs actual results."""
    pks = sorted(theta_by_game)
    thetas = np.array([theta_by_game[pk] for pk in pks])
    grid = np.unique(np.round(thetas, 3))
    home_cum, away_cum = samplers(M, grid, RE)
    group = np.repeat(np.searchsorted(grid, np.round(thetas, 3)), reps)
    sim = games(home_cum, away_cum, len(group), rng, group=group)

    by_game = {}
    for r in rows:
        g = by_game.setdefault(r["gamePk"], {"home": 0, "away": 0, "inning": 0, "last": None})
        g["home" if r["half"] == "bottom" else "away"] += int(r["runs"])
        g["inning"] = max(g["inning"], int(r["inning"]))
        g["last"] = r
    obs = []
    for pk in pks:
        g = by_game[pk]
        last = g["last"]
        if int(last["next_score_diff"]) != g["home"] - g["away"]:
            raise ValueError(f"Run totals disagree with the final score in {pk}")
        complete = g["inning"] >= 9 and (int(last["next_outs"]) >= 3 or
                                         (last["half"] == "bottom" and g["home"] > g["away"]))
        obs.append({**g, "complete": complete,
                    "walk_off": last["half"] == "bottom" and g["home"] > g["away"] and int(last["next_outs"]) < 3})
    keep = np.array([o["complete"] for o in obs])
    oh, oa = np.array([o["home"] for o in obs])[keep], np.array([o["away"] for o in obs])[keep]
    oi = np.array([o["inning"] for o in obs])[keep]
    ow = np.array([o["walk_off"] for o in obs])[keep]
    sh, sa, si, sw = sim["home"], sim["away"], sim["innings"], sim["walk_off"]
    stats = [("P(home team wins)", sh > sa, oh > oa), ("P(extra innings)", si >= 10, oi >= 10),
             ("P(walk-off win)", sw, ow), ("P(one-run game)", np.abs(sh - sa) == 1, np.abs(oh - oa) == 1),
             ("P(margin of 5 or more)", np.abs(sh - sa) >= 5, np.abs(oh - oa) >= 5),
             ("Runs per game, home team", sh, oh), ("Runs per game, away team", sa, oa),
             ("Runs per game, both teams", sh + sa, oh + oa)]
    lines = [f"Games simulated: {len(group):,} ({reps} per evaluation game, each with its own θ). Observed: "
             f"{keep.sum():,} of the same games that went at least 9 innings.", "",
             "| Statistic | Simulated | Observed | Obs − sim | z |", "|---|---|---|---|---|"]
    out = []
    for label, s, o in stats:
        s, o = np.asarray(s, float), np.asarray(o, float)
        se = (o.var(ddof=1) / len(o) + s.var(ddof=1) / len(s)) ** 0.5
        z = (o.mean() - s.mean()) / se
        out.append({"statistic": label, "simulated": s.mean(), "observed": o.mean(), "se": se, "z": z})
        lines.append(f"| {label} | {s.mean():.3f} | {o.mean():.3f} | {o.mean() - s.mean():+.3f} | {z:+.1f} |")
    margins = ["| Final margin (home − away) | Simulated | Observed |", "|---|---|---|"]
    for lo, hi, label in [(-99, -5, "−5 or less"), (-4, -3, "−4 to −3"), (-2, -2, "−2"), (-1, -1, "−1"),
                          (1, 1, "+1"), (2, 2, "+2"), (3, 4, "+3 to +4"), (5, 99, "+5 or more")]:
        s_share = ((sh - sa >= lo) & (sh - sa <= hi)).mean()
        o_share = ((oh - oa >= lo) & (oh - oa <= hi)).mean()
        margins.append(f"| {label} | {s_share:.3f} | {o_share:.3f} |")
    return out, lines + [""] + margins


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--train", type=Path, nargs="+", help="transitions.csv file(s) for the training seasons")
    parser.add_argument("--train-seasons", nargs="+", default=["2023", "2024"])
    parser.add_argument("--train-counts", type=Path,
                        help="Instead of --train: a transitions_with_runs_*.csv count export (smoke tests only)")
    parser.add_argument("--validate", type=Path, nargs="+", help="transitions.csv file(s) for held-out games")
    parser.add_argument("--validate-seasons", nargs="+", default=["2025", "2026"])
    parser.add_argument("--eval-batch", type=Path, help="Batch with Kalshi pregame quotes, for part E")
    parser.add_argument("--games", type=int, default=200_000, help="Simulated games per situation in part A")
    parser.add_argument("--half-innings", type=int, default=1_000_000)
    parser.add_argument("--reps", type=int, default=50, help="Simulations per evaluation game in part E")
    parser.add_argument("--seed", type=int, default=2026)
    parser.add_argument("--out", type=Path, default=Path("results/simulation"))
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(args.seed)
    summary = {}

    M = normalize(counts_from_export(COMMITTED))
    RE = run_expectancy(M)
    rows, lines = part_a(M, RE, args.games, rng)
    write_csv(args.out / "recursion_check.csv", rows, list(rows[0]))
    summary["recursion_check"] = rows
    report = ["# Simulation results", "",
              "Every number here comes from `python -m scripts.simulate` (see the docstring for the full "
              f"command). Random seed {args.seed}.", ""] + lines

    if (args.train or args.train_counts) and args.validate:
        if args.train:
            train_rows = read_transitions(args.train, set(args.train_seasons))
            Ct = transition_counts(train_rows)
            train_label = f"{min(args.train_seasons)}–{max(args.train_seasons)}"
        else:
            Ct = counts_from_export(args.train_counts)
            train_label = f"the export {args.train_counts.name}"
        Mt = normalize(Ct)
        REt = run_expectancy(Mt)
        held = read_transitions(args.validate, set(args.validate_seasons))
        halves = observed_half_innings(held)
        held_label = f"{min(args.validate_seasons)}–{max(args.validate_seasons)}"
        report += ["## Training and held-out data", "",
                   f"- **Training:** {int(Ct.sum()):,} plate appearances from {train_label}.",
                   f"- **Held out:** {len(held):,} plate appearances in {len({r['gamePk'] for r in held}):,} games "
                   f"from {held_label}, never used to fit anything.", "",
                   "The matrix matches one-step frequencies by construction. The statistics below span many plate "
                   "appearances, so they test whether the Markov assumption holds over whole half-innings and "
                   "games. Observed values show ± one standard error. z = (observed − exact) / standard error.", ""]

        # B. Half-innings from 0 outs, bases empty (innings 1-8 and top 9), and from the extra-inning start.
        cum = cumulative(Mt)
        regular = [h for h in halves if h["complete"] and h["start"] == EMPTY
                   and (h["inning"] <= 8 or (h["inning"] == 9 and h["half"] == "top"))]
        extras = [h for h in halves if h["complete"] and h["inning"] >= 10 and h["half"] == "top"
                  and h["start"] == RUNNER_ON_2B]
        summary["half_innings"] = {}
        for label, start, subset, n_sim in [("innings 1–8 and the top of the 9th, starting with 0 outs and the "
                                             "bases empty", EMPTY, regular, args.half_innings),
                                            ("tops of extra innings, starting with 0 outs and a runner on 2nd",
                                             RUNNER_ON_2B, extras, args.half_innings // 4)]:
            exact = exact_half_inning(Mt, start)
            simulated = simulated_half_inning(half_innings(cum, np.full(n_sim, start), rng))
            observed = observed_stats(subset)
            rows, table = compare_table(HALF_STATS, exact, simulated, observed, len(subset))
            summary["half_innings"][state_name(start)] = rows
            write_csv(args.out / f"half_inning_stats_{'regular' if start == EMPTY else 'extras'}.csv", rows,
                      list(rows[0]))
            report += [f"## B{'1' if start == EMPTY else '2'}. Half-innings: {label}", "",
                       f"Simulated: {n_sim:,} half-innings.", ""] + table + [""]

        # C. Runs from each state to the end of the half-inning.
        complete = [h for h in halves if h["complete"] and (h["inning"] <= 8 or
                                                            (h["inning"] == 9 and h["half"] == "top"))]
        re_exact, score_exact = exact_by_state(Mt)
        by_state = observed_by_state(complete)
        rows = []
        table = ["| State at the start of a plate appearance | PAs held out | Expected runs, chain | Observed | "
                 "z | P(≥1 run), chain | Observed |", "|---|---|---|---|---|---|---|"]
        for s in range(END):
            n, mean, share, se = by_state[s]
            z = (mean - re_exact[s]) / se
            rows.append({"state": state_name(s), "plate_appearances": n, "expected_runs_chain": re_exact[s],
                         "expected_runs_observed": mean, "z": z, "p_score_chain": score_exact[s],
                         "p_score_observed": share})
            table.append(f"| {state_name(s)} | {n:,} | {re_exact[s]:.3f} | {mean:.3f} | {z:+.1f} | "
                         f"{score_exact[s]:.3f} | {share:.3f} |")
        write_csv(args.out / "runs_by_state.csv", rows, list(rows[0]))
        summary["runs_by_state"] = rows
        report += ["## C. Runs from each base/out state to the end of the half-inning", "",
                   "Innings 1–8 and the top of the 9th, complete half-innings only.", ""] + table + [""]

        # D. Runs per half-inning by inning.
        rows = []
        table = ["| Inning | Half-innings | Observed runs | Chain | Obs − chain | z |", "|---|---|---|---|---|---|"]
        for inning in range(1, 10):
            subset = [h["runs"] for h in regular if h["inning"] == inning]
            mean, se = np.mean(subset), np.std(subset, ddof=1) / len(subset) ** 0.5
            z = (mean - REt[EMPTY]) / se
            rows.append({"inning": inning, "half_innings": len(subset), "observed": mean, "chain": REt[EMPTY], "z": z})
            label = "9 (top only)" if inning == 9 else str(inning)
            table.append(f"| {label} | {len(subset):,} | {mean:.3f} | {REt[EMPTY]:.3f} | {mean - REt[EMPTY]:+.3f} | "
                         f"{z:+.1f} |")
        write_csv(args.out / "runs_by_inning.csv", rows, list(rows[0]))
        summary["runs_by_inning"] = rows
        report += ["## D. Runs per half-inning, by inning", "",
                   "The chain treats every inning alike. Real lineups do not: the 1st inning always starts with the "
                   "top of the batting order.", ""] + table + [""]

        # E. Whole games with per-game θ.
        if args.eval_batch:
            folder = args.eval_batch / "evaluation"
            with (folder / "usable_games.csv").open(encoding="utf-8-sig", newline="") as source:
                usable = {r["gamePk"] for r in csv.DictReader(source)}
            with (folder / "pregame_quotes.csv").open(encoding="utf-8-sig", newline="") as source:
                quotes = {r["gamePk"]: float(r["home_midpoint"]) for r in csv.DictReader(source) if r["gamePk"] in usable}
            thetas, curve = theta_grid(Mt)
            theta_by_game = {pk: solve_theta(p, thetas, curve) for pk, p in quotes.items()}
            game_rows = [r for r in held if r["gamePk"] in theta_by_game]
            rows, table = game_table(game_rows, theta_by_game, Mt, REt, args.reps, rng)
            write_csv(args.out / "game_stats.csv", rows, list(rows[0]))
            summary["games"] = rows
            th = np.array(list(theta_by_game.values()))
            report += ["## E. Whole games, each simulated with its own pregame θ", "",
                       f"θ for these {len(th):,} games: median {np.median(th):+.3f}, middle 90% "
                       f"{np.percentile(th, 5):+.3f} to {np.percentile(th, 95):+.3f}.", ""] + table + [""]

    (args.out / "SIMULATION.md").write_text("\n".join(report) + "\n", encoding="utf-8")
    (args.out / "summary.json").write_text(json.dumps(summary, indent=1, default=float) + "\n")
    print(f"Wrote {args.out / 'SIMULATION.md'}")


if __name__ == "__main__":
    main()

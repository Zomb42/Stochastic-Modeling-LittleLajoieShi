"""Compare baseline transition matrices across seasons and training windows.

Writes a run-expectancy table (expected runs for the rest of the half-inning from each of the
24 base/out states) for every season and window, plus a short markdown report. If the seasons
look alike, the windows will give nearly the same win probabilities.

    python -m scripts.fit_baselines --transitions <csv> [<csv> ...] --out results/baselines
"""

import argparse
import csv
from pathlib import Path

import numpy as np

from src.mlb_kalshi.model import (K, WinModel, normalize, read_transitions, run_expectancy,
                                  solve_theta, theta_grid, transition_counts)

WINDOWS = {"2023": {"2023"}, "2023-24": {"2023", "2024"}, "2023-25": {"2023", "2024", "2025"},
           "2026": {"2026"}, "2023-26": {"2023", "2024", "2025", "2026"}}
BASES = ["___", "1__", "_2_", "12_", "__3", "1_3", "_23", "123"]


def fit_windows(paths):
    rows = read_transitions(paths)
    seasons = sorted({r["season"] for r in rows})
    by_season = {s: transition_counts([r for r in rows if r["season"] == s]) for s in seasons}
    windows = {name: sum(by_season[s] for s in members)
               for name, members in WINDOWS.items() if members <= set(seasons)}
    return seasons, by_season, windows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--transitions", type=Path, nargs="+", required=True)
    parser.add_argument("--out", type=Path, default=Path("results/baselines"))
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    seasons, by_season, windows = fit_windows(args.transitions)
    tables = {**{s: by_season[s] for s in seasons}, **{f"window {w}": C for w, C in windows.items()}}
    RE = {name: run_expectancy(normalize(C)) for name, C in tables.items()}
    with (args.out / "run_expectancy.csv").open("w", newline="") as dest:
        writer = csv.writer(dest)
        writer.writerow(["table", "plate_appearances", *[f"{o}out_{b}" for o in range(3) for b in BASES]])
        for name, C in tables.items():
            writer.writerow([name, int(C.sum()), *np.round(RE[name][:24], 4)])

    lines = ["# Baseline transition matrices by season", "",
             "Expected runs for the rest of the half-inning (run expectancy), by season. "
             "Rows: season; columns: base/out state.", "",
             "| Season | PAs | " + " | ".join(f"{b} {o}o" for o in range(3) for b in BASES) + " |",
             "|---|---|" + "---|" * 24]
    for s in seasons:
        lines.append(f"| {s} | {int(by_season[s].sum()):,} | " + " | ".join(f"{v:.2f}" for v in RE[s][:24]) + " |")
    lines += ["", "## Summary per table", "",
              "Runs per 9 innings is 9 x RE(0 outs, empty). θ for 60% is the strength factor that sets "
              "the first-pitch home win probability to 60% under that table.", "",
              "| Table | PAs | Runs per 9 | Max abs RE gap vs 2023-24 | θ for 60% |", "|---|---|---|---|---|"]
    ref = RE.get("window 2023-24")
    for name, C in tables.items():
        M = normalize(C)
        thetas, pregame = theta_grid(M)
        gap = np.abs(RE[name][:24] - ref[:24]).max() if ref is not None else float("nan")
        lines.append(f"| {name} | {int(C.sum()):,} | {9 * RE[name][0]:.2f} | {gap:.3f} | "
                     f"{solve_theta(0.6, thetas, pregame):+.4f} |")
    (args.out / "BASELINES.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    main()

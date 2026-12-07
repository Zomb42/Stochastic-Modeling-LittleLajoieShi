"""Is the transition matrix the same in every season? Fit it on each season separately (disjoint data) and test.

  1. For each of the 24 starting base/out states: a likelihood-ratio test (G-test) of "the four seasons share one
     row of transition probabilities". Outcomes are (next state, runs on the play). Outcomes with an expected count
     below 5 in any season are pooled into one "other" outcome so the chi-square approximation holds.
     G = 2 * sum O log(O / E), df = (seasons - 1) * (outcomes - 1). Holm's correction for testing 24 states.
  2. Effect size: run expectancy RE(s) by season with standard errors from a game bootstrap within each season
     (whole games resampled, so plate appearances of the same game stay together).

    python -m scripts.season_stability --transitions data_local/train2023_2024/training/transitions.csv \
        data_local/seasons2025_2026/training/transitions.csv --out results/baselines
"""

import argparse
import json
from collections import defaultdict
from pathlib import Path

import numpy as np
from scipy.stats import chi2

from scripts.disagreement import BLUE, INK, INK2, ORANGE, AQUA, pyplot, style
from src.mlb_kalshi.model import END, N_STATES, MAX_RUNS_PA, normalize, read_transitions, run_expectancy, transition_of

SEASONS = ("2023", "2024", "2025", "2026")
VIOLET = "#6a4ce2"


def state_name(s):
    outs, b = divmod(s, 8)
    return f"{outs} out, " + ("".join(c if b & bit else "_" for c, bit in zip("123", (1, 2, 4))))


def re_fast(C):
    """Run expectancy from counts C[r, s, s'] by the fundamental matrix: RE = (I - Q)^-1 b."""
    tot = C.sum(axis=(0, 2))[:END]
    M = C[:, :END, :] / tot[None, :, None]
    Q = M[:, :, :END].sum(0)
    b = (np.arange(MAX_RUNS_PA + 1)[:, None] * M.sum(2)).sum(0)
    return np.linalg.solve(np.eye(END) - Q, b)


def g_test(table):
    """Likelihood-ratio test of homogeneity for a seasons x outcomes table, pooling sparse outcomes."""
    table = table[:, table.sum(0) > 0]
    expected = np.outer(table.sum(1), table.sum(0)) / table.sum()
    sparse = (expected < 5).any(0)
    if sparse.any():
        table = np.column_stack([table[:, ~sparse], table[:, sparse].sum(1)])
        expected = np.outer(table.sum(1), table.sum(0)) / table.sum()
    with np.errstate(divide="ignore", invalid="ignore"):
        G = 2 * np.nansum(np.where(table > 0, table * np.log(table / expected), 0))
    df = (table.shape[0] - 1) * (table.shape[1] - 1)
    return float(G), int(df), float(chi2.sf(G, df)), int(table.shape[1])


def holm(p):
    order = np.argsort(p)
    adj = np.empty_like(p)
    running = 0.0
    for rank, i in enumerate(order):
        running = max(running, min(1.0, (len(p) - rank) * p[i]))
        adj[i] = running
    return adj


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--transitions", type=Path, nargs="+", required=True)
    parser.add_argument("--out", type=Path, default=Path("results/baselines"))
    parser.add_argument("--boot", type=int, default=200)
    parser.add_argument("--seed", type=int, default=7)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)

    rows = read_transitions(args.transitions)
    per_game = {s: defaultdict(lambda: np.zeros((MAX_RUNS_PA + 1, N_STATES, N_STATES))) for s in SEASONS}
    for row in rows:
        t = transition_of(row)
        if t is not None and row["season"] in per_game:
            per_game[row["season"]][row["gamePk"]][t] += 1
    games = {s: np.stack(list(per_game[s].values())) for s in SEASONS}
    C = {s: games[s].sum(0) for s in SEASONS}
    RE = {s: re_fast(C[s]) for s in SEASONS}
    for s in SEASONS:   # the fast formula agrees with the project's iterative one
        assert np.abs(RE[s] - run_expectancy(normalize(C[s]))[:END]).max() < 1e-8

    # 1. G-tests, one per starting state
    tests = []
    for s in range(END):
        table = np.stack([C[y][:, s, :].reshape(-1) for y in SEASONS])
        G, df, p, k = g_test(table)
        tests.append({"state": state_name(s), "pas": int(table.sum()), "outcomes": k, "G": G, "df": df, "p": p})
    p = np.array([t["p"] for t in tests])
    for t, a in zip(tests, holm(p)):
        t["p_holm"] = float(a)
    G_all, df_all = sum(t["G"] for t in tests), sum(t["df"] for t in tests)
    p_all = float(chi2.sf(G_all, df_all))
    # same test for each pair of consecutive seasons, overall only
    pairs = {}
    for a, b in zip(SEASONS[:-1], SEASONS[1:]):
        Gp, dfp = 0.0, 0
        for s in range(END):
            G, df, _, _ = g_test(np.stack([C[a][:, s, :].reshape(-1), C[b][:, s, :].reshape(-1)]))
            Gp, dfp = Gp + G, dfp + df
        pairs[f"{a} vs {b}"] = {"G": Gp, "df": dfp, "p": float(chi2.sf(Gp, dfp))}

    # 2. Game bootstrap of run expectancy
    rng = np.random.default_rng(args.seed)
    se = {}
    for y in SEASONS:
        flat = games[y].reshape(len(games[y]), -1)
        draws = []
        for _ in range(args.boot):
            w = np.bincount(rng.integers(0, len(flat), len(flat)), minlength=len(flat)).astype(float)
            draws.append(re_fast((w @ flat).reshape(C[y].shape)))
        se[y] = np.array(draws).std(0, ddof=1)
    runs9 = {y: 9 * RE[y][0] for y in SEASONS}
    runs9_se = {y: 9 * se[y][0] for y in SEASONS}
    loaded = 7
    z_loaded = (RE["2025"][loaded] - RE["2023"][loaded]) / np.hypot(se["2025"][loaded], se["2023"][loaded])
    z_runs = (runs9["2023"] - runs9["2024"]) / np.hypot(runs9_se["2023"], runs9_se["2024"])
    # pairwise z for every state between each season and the 4-season mean
    max_gap = {y: float(np.abs(RE[y] - np.mean([RE[x] for x in SEASONS], 0)).max()) for y in SEASONS}
    z_all = []
    for i, a in enumerate(SEASONS):
        for b in SEASONS[i + 1:]:
            z_all += list((RE[a] - RE[b]) / np.hypot(se[a], se[b]))
    z_all = np.array(z_all)

    # Figure
    plt = pyplot()
    fig, ax = plt.subplots(figsize=(11, 4.6))
    colors = dict(zip(SEASONS, (BLUE, ORANGE, AQUA, VIOLET)))
    x = np.arange(END)
    for j, y in enumerate(SEASONS):
        ax.errorbar(x + (j - 1.5) * 0.17, RE[y], yerr=2 * se[y], fmt="o", ms=4, color=colors[y], elinewidth=1,
                    capsize=0, label=y)
    ax.set_xticks(x, [state_name(s).replace(" out, ", "o ") for s in range(END)], rotation=60, fontsize=8)
    ax.set_ylabel("Expected runs to end of half-inning")
    ax.set_title("Run expectancy by base/out state, fitted on each season separately (bars: ±2 game-bootstrap s.e.)",
                 loc="left", fontsize=10)
    ax.legend(frameon=False, ncol=4, fontsize=9)
    style(ax)
    fig.tight_layout()
    fig.savefig(args.out / "RE_by_season.png", dpi=140)
    plt.close(fig)

    lines = ["# Season stability: is the transition matrix the same in every season?", "",
             "Generated by `python -m scripts.season_stability`. Each season's matrix is fitted on that season's "
             "plate appearances only (disjoint data).", "",
             "## 1. Likelihood-ratio test of one shared matrix", "",
             f"Over all 24 starting states: G = {G_all:,.1f} on {df_all} degrees of freedom, p = {p_all:.2g}. "
             f"States significant at 5%: {(p < 0.05).sum()} of 24 (about 1.2 expected by chance); after Holm's "
             f"correction: {(np.array([t['p_holm'] for t in tests]) < 0.05).sum()}.", "",
             "| Consecutive seasons | G | df | p |", "|---|---|---|---|"]
    lines += [f"| {k} | {v['G']:,.1f} | {v['df']} | {v['p']:.2g} |" for k, v in pairs.items()]
    lines += ["", "| Starting state | PAs (4 seasons) | Outcomes tested | G | df | p | p (Holm) |",
              "|---|---|---|---|---|---|---|"]
    lines += [f"| {t['state']} | {t['pas']:,} | {t['outcomes']} | {t['G']:.1f} | {t['df']} | {t['p']:.3g} | "
              f"{t['p_holm']:.3g} |" for t in tests]
    lines += ["", "## 2. Effect size: run expectancy by season (± one game-bootstrap standard error)", "",
              "![Run expectancy by season](RE_by_season.png)", "",
              "| State | " + " | ".join(SEASONS) + " |", "|---|" + "---|" * len(SEASONS)]
    lines += [f"| {state_name(s)} | " + " | ".join(f"{RE[y][s]:.3f} ± {se[y][s]:.3f}" for y in SEASONS) + " |"
              for s in range(END)]
    lines += ["", f"Runs per 9 innings (9 × RE(0 out, empty)): " + ", ".join(
        f"{y} {runs9[y]:.2f} ± {runs9_se[y]:.2f}" for y in SEASONS) + f". 2023 vs 2024: z = {z_runs:+.1f}.",
              f"Bases loaded, 0 out, 2023 vs 2025: {RE['2023'][loaded]:.3f} vs {RE['2025'][loaded]:.3f}, "
              f"z = {z_loaded:+.2f}.",
              f"Across all 6 season pairs × 24 states (144 comparisons), |z| > 2 in {(np.abs(z_all) > 2).sum()} "
              f"(about 7 expected by chance); largest |z| = {np.abs(z_all).max():.1f}. Largest gap between a "
              "season's RE and the 4-season mean: " + ", ".join(f"{y} {max_gap[y]:.3f}" for y in SEASONS) + ".", ""]
    (args.out / "SEASON_STABILITY.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    (args.out / "season_stability.json").write_text(json.dumps(
        {"G": G_all, "df": df_all, "p": p_all, "pairs": pairs, "tests": tests,
         "RE": {y: RE[y].tolist() for y in SEASONS}, "RE_se": {y: se[y].tolist() for y in SEASONS},
         "runs9": runs9, "runs9_se": runs9_se, "z_loaded": float(z_loaded), "z_runs_2023_2024": float(z_runs),
         "n_abs_z_over_2": int((np.abs(z_all) > 2).sum()), "max_abs_z": float(np.abs(z_all).max())},
        indent=1) + "\n")
    print(f"Wrote {args.out / 'SEASON_STABILITY.md'}")


if __name__ == "__main__":
    main()

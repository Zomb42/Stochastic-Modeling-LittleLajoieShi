"""Print-ready heatmap of the 24 x 25 transition matrix (base/out state -> next base/out state or 3 outs).

Reads results/baselines/transition_matrix_2023-26.csv (runs on the play summed out) and writes
results/baselines/transition_matrix.png. The interactive version is the claude.ai artifact linked in the report.

    python -m scripts.plot_matrix
"""

import csv
from pathlib import Path

import numpy as np
from matplotlib.colors import LinearSegmentedColormap, PowerNorm

from scripts.disagreement import INK, INK2, pyplot

SRC = Path("results/baselines/transition_matrix_2023-26.csv")
OUT = Path("results/baselines/transition_matrix.png")


def main():
    with SRC.open() as f:
        rows = list(csv.reader(f))
    cols = rows[0][2:-1]                      # 24 next states + "3 outs"
    names = [r[0] for r in rows[1:]]
    pas = [int(r[1]) for r in rows[1:]]
    P = np.array([[float(x) for x in r[2:-1]] for r in rows[1:]])
    assert P.shape == (24, 25) and np.allclose(P.sum(1), 1, atol=2e-3)

    plt = pyplot()
    fig, ax = plt.subplots(figsize=(10, 8.2))
    cmap = LinearSegmentedColormap.from_list("blue", ["#ffffff", "#d6e6f7", "#257de0", "#0b2f5c"])
    # square-root color scale so 1-5% transitions are visible next to the 68% out
    ax.imshow(P, cmap=cmap, norm=PowerNorm(0.5, vmin=0, vmax=0.7), aspect="auto")
    for i in range(24):
        for j in range(25):
            p = P[i, j]
            if p >= 0.005:
                ax.text(j, i, f"{100 * p:.0f}", ha="center", va="center", fontsize=7,
                        color="white" if p > 0.25 else INK)
    for k in (8, 16):                         # separate the 0 / 1 / 2 out blocks
        ax.axhline(k - 0.5, color=INK, lw=1)
        ax.axvline(k - 0.5, color=INK, lw=1)
    ax.axvline(23.5, color=INK, lw=1)
    short = lambda s: s.split(" ")[-1].replace("_", "-")   # "0 out 12_" -> "12-" (a plain "_" renders as a line)
    ax.set_xticks(range(25), [short(c) for c in cols[:24]] + ["3 outs"], rotation=90, fontsize=8, family="monospace")
    ax.set_yticks(range(24), [f"{n.replace('_', '-')}  ({p:,})" for n, p in zip(names, pas)], fontsize=8, family="monospace")
    ax.xaxis.tick_top()
    for k, lab in enumerate(("0 out", "1 out", "2 out")):
        ax.text(8 * k + 3.5, -3.2, f"next state: {lab}", ha="center", fontsize=9, color=INK2)
    ax.tick_params(length=0)
    for s in ax.spines.values():
        s.set_visible(False)
    ax.set_ylabel("Starting state (plate appearances, 2023-26)", fontsize=9, color=INK2)
    fig.tight_layout()
    fig.savefig(OUT, dpi=200)
    print(f"Wrote {OUT}")


if __name__ == "__main__":
    main()

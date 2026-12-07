"""One game, plate appearance by plate appearance: Kalshi's price next to the Markov chain's forecast.

Shows exactly when forecasts are made. The chain is re-evaluated at the first pitch of every plate
appearance (PA) from that moment's inning, half, outs, runners, and score. The Kalshi value at that PA
is the midpoint of the last 1-minute candle that ended before the first pitch. A PA is scored only if
that quote passes the alignment rules (`eligible`).

    python -m scripts.game_timeline --batch data/sample_batch --game 777486 --out results/timelines
    python -m scripts.game_timeline --batch data_local/seasons2025_2026 --game <gamePk> --out results/timelines

`--batch` is a folder holding evaluation/games.csv (or usable_games.csv), evaluation/pregame_quotes.csv,
and evaluation/raw/. The included snapshot in `data/sample_batch/` has one such game (777486, BOS at SEA,
2025-06-16). The matrix defaults to the committed 2023-26 count export.
"""

import argparse
import csv
import json
from pathlib import Path

from src.mlb_kalshi.alignment import align_pa, home_candles
from src.mlb_kalshi.game_state import reconstruct
from src.mlb_kalshi.kalshi import write_csv
from src.mlb_kalshi.model import (WinModel, counts_from_export, normalize, read_transitions, run_expectancy,
                                  solve_theta, theta_grid, transition_counts)

COMMITTED = Path("results/baselines/transitions_with_runs_2023-26.csv")


def read_rows(path):
    with path.open(encoding="utf-8-sig", newline="") as source:
        return list(csv.DictReader(source))


def timeline(batch, pk, M):
    folder = batch / "evaluation"
    manifest = folder / "usable_games.csv" if (folder / "usable_games.csv").exists() else folder / "games.csv"
    game = next(g for g in read_rows(manifest) if g["gamePk"] == str(pk))
    quote = next(q for q in read_rows(folder / "pregame_quotes.csv") if q["gamePk"] == str(pk))
    ticker = game["ticker"]
    feed = json.loads((folder / "raw" / f"{pk}_feed.json").read_bytes())
    raw = json.loads((folder / "raw" / f"{pk}_{ticker}_candles.json").read_bytes())["candlesticks"]
    candles = home_candles(raw, ticker, feed)
    pas = reconstruct(feed)[0]
    aligned = align_pa(pas, candles)

    RE = run_expectancy(M)
    pregame = float(quote["home_midpoint"])
    theta = solve_theta(pregame, *theta_grid(M))
    base, tilted = WinModel(M, 0.0, RE), WinModel(M, theta, RE)
    start = aligned[0]["anchor_ts"]
    rows = []
    for r in aligned:
        d = r["before_home_score"] - r["before_away_score"]
        state = (r["inning"], r["half"], r["before_outs"], r["before_bases"], d)
        rows.append({"pa_index": r["pa_index"], "inning": r["inning"], "half": r["half"],
                     "outs": r["before_outs"], "bases": r["before_bases"] or "empty",
                     "away_score": r["before_away_score"], "home_score": r["before_home_score"],
                     "first_pitch_utc": r["first_pitch_utc"],
                     "minutes_since_first_pitch": round((r["anchor_ts"] - start) / 60, 2),
                     "quote_end_utc": r["quote_end_utc"],
                     "quote_age_seconds": None if r["quote_age_seconds"] is None else round(r["quote_age_seconds"], 1),
                     "spread": None if r["spread"] is None else round(r["spread"], 4),
                     "kalshi_mid": None if r["home_mid"] is None else round(r["home_mid"], 4),
                     "eligible": r["eligible"],
                     "model_no_theta": round(base.win_prob(*state), 4), "model_theta": round(tilted.win_prob(*state), 4)})
    teams = feed["gameData"]["teams"]
    final = feed["liveData"]["linescore"]["teams"]
    info = {"gamePk": pk, "ticker": ticker, "away": teams["away"]["abbreviation"],
            "home": teams["home"]["abbreviation"], "date": feed["gameData"]["datetime"]["officialDate"],
            "pregame": pregame, "theta": theta, "away_runs": final["away"]["runs"], "home_runs": final["home"]["runs"],
            "start_ts": start, "candles": [(c["end_period_ts"], c["home_mid"]) for c in candles]}
    return rows, info


def plot(rows, info, path):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    end = info["start_ts"] + 60 * (rows[-1]["minutes_since_first_pitch"] + 10)
    minute = [((t - info["start_ts"]) / 60, p) for t, p in info["candles"]
              if p is not None and info["start_ts"] - 600 <= t <= end]
    x = [r["minutes_since_first_pitch"] for r in rows]
    fig, ax = plt.subplots(figsize=(11, 4.8))
    ax.plot([m for m, _ in minute], [p for _, p in minute], color="#9aa5b1", lw=1,
            label="Kalshi, every 1-minute candle (midpoint)")
    ax.step(x, [r["model_theta"] for r in rows], where="post", color="#156082", lw=2,
            label="Markov chain with θ (updated each plate appearance)")
    ax.step(x, [r["model_no_theta"] for r in rows], where="post", color="#156082", lw=1, ls="--",
            label="Markov chain without θ")
    good = [r for r in rows if r["eligible"]]
    bad = [r for r in rows if not r["eligible"] and r["kalshi_mid"] is not None]
    ax.scatter([r["minutes_since_first_pitch"] for r in good], [r["kalshi_mid"] for r in good], s=16,
               color="#D3AD4C", zorder=3, label="Kalshi quote used at a scored plate appearance")
    ax.scatter([r["minutes_since_first_pitch"] for r in bad], [r["kalshi_mid"] for r in bad], s=16,
               facecolors="none", edgecolors="#D3AD4C", zorder=3, label="Quote failed the timing/spread rules")
    seen = set()
    for r in rows:
        key = (r["inning"], r["half"])
        if key not in seen and r["half"] == "top":
            ax.axvline(r["minutes_since_first_pitch"], color="#e3e6ea", lw=0.8, zorder=0)
            ax.text(r["minutes_since_first_pitch"], 1.01, str(r["inning"]), fontsize=8, ha="center",
                    transform=ax.get_xaxis_transform())
        seen.add(key)
    ax.set_ylim(0, 1)
    ax.set_xlabel("Minutes since first pitch (numbers on top: start of each inning)")
    ax.set_ylabel(f"P({info['home']} wins)")
    ax.set_title(f"{info['away']} at {info['home']}, {info['date']}: final {info['away_runs']}–{info['home_runs']}. "
                 f"Pregame {info['pregame']:.3f}, θ = {info['theta']:+.3f}", fontsize=10, pad=16)
    ax.legend(fontsize=8, loc="lower left")
    fig.tight_layout()
    fig.savefig(path, dpi=130)
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--batch", type=Path, default=Path("data/sample_batch"))
    parser.add_argument("--game", type=int, nargs="+", default=[777486])
    parser.add_argument("--counts", type=Path, default=COMMITTED)
    parser.add_argument("--transitions", type=Path, nargs="+", help="Fit the matrix from these instead of --counts")
    parser.add_argument("--seasons", nargs="+", help="Seasons to keep from --transitions")
    parser.add_argument("--out", type=Path, default=Path("results/timelines"))
    parser.add_argument("--no-plot", action="store_true")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    C = (transition_counts(read_transitions(args.transitions, set(args.seasons) if args.seasons else None))
         if args.transitions else counts_from_export(args.counts))
    M = normalize(C)
    for pk in args.game:
        rows, info = timeline(args.batch, pk, M)
        stem = f"{info['date']}_{info['away']}_at_{info['home']}_{pk}"
        write_csv(args.out / f"{stem}.csv", rows, list(rows[0]))
        if not args.no_plot:
            plot(rows, info, args.out / f"{stem}.png")
        print(f"Wrote {args.out / stem}.csv ({len(rows)} plate appearances, "
              f"{sum(r['eligible'] for r in rows)} scored)")


if __name__ == "__main__":
    main()

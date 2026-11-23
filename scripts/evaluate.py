"""Score Markov-chain win probabilities and Kalshi midpoints on aligned plate appearances.

For each training window, the baseline matrix gives a no-θ forecast. A θ forecast uses the θ that
makes the first-pitch home win probability equal the game's last pregame Kalshi midpoint.
Observations are plate appearances whose pre-first-pitch Kalshi quote passes the alignment rules
(same recorded state, quote age <= 60 s, spread <= 5 cents).

A window is "strictly earlier" for an evaluation season when all its seasons precede it; only
those pairs support claims about beating the market in real time.

    python -m scripts.evaluate --transitions <csv> [<csv> ...] --eval-batch <batch root> --out results/evaluation
"""

import argparse
import csv
import json
from pathlib import Path

import numpy as np

from scripts.fit_baselines import WINDOWS, fit_windows
from src.mlb_kalshi.alignment import align_pa, home_candles
from src.mlb_kalshi.game_state import reconstruct
from src.mlb_kalshi.kalshi import write_csv
from src.mlb_kalshi.model import WinModel, normalize, run_expectancy, solve_theta, theta_grid

INNING_GROUPS = [("1-3", 1, 3), ("4-6", 4, 6), ("7-9", 7, 9), ("10+", 10, 99)]


def read_rows(path):
    with path.open(encoding="utf-8-sig", newline="") as source:
        return list(csv.DictReader(source))


def observations(batch, models):
    folder = batch / "evaluation"
    quotes = {q["gamePk"]: q for q in read_rows(folder / "pregame_quotes.csv")}
    games = read_rows(folder / "usable_games.csv")
    obs, game_rows = [], []
    for n, game in enumerate(games, 1):
        pk, ticker = game["gamePk"], game["ticker"]
        feed = json.loads((folder / "raw" / f"{pk}_feed.json").read_bytes())
        pas = reconstruct(feed)[0]
        raw = json.loads((folder / "raw" / f"{pk}_{ticker}_candles.json").read_bytes())["candlesticks"]
        aligned = [r for r in align_pa(pas, home_candles(raw, ticker, feed)) if r["eligible"]]
        final = feed["liveData"]["linescore"]["teams"]
        home_win = int(final["home"]["runs"] > final["away"]["runs"])
        season = feed["gameData"]["datetime"]["officialDate"][:4]
        pregame = float(quotes[pk]["home_midpoint"])
        game_row = {"gamePk": pk, "season": season, "home_win": home_win, "pregame_mid": pregame,
                    "innings": len(feed["liveData"]["linescore"]["innings"]), "observations": len(aligned)}
        fitted = {}
        for name, (M, RE, base, thetas, curve) in models.items():
            theta = solve_theta(pregame, thetas, curve)
            tilted = WinModel(M, theta, RE)
            if abs(tilted.pregame() - pregame) > 1e-3:
                raise ValueError(f"theta for {pk} misses the pregame price: {tilted.pregame()} vs {pregame}")
            fitted[name] = (base, tilted)
            game_row[f"theta_{name}"] = round(theta, 5)
        game_rows.append(game_row)
        for r in aligned:
            row = {"gamePk": pk, "season": season, "pa_index": r["pa_index"], "inning": r["inning"],
                   "half": r["half"], "outs": r["before_outs"], "bases": r["before_bases"],
                   "score_diff": r["before_home_score"] - r["before_away_score"],
                   "home_win": home_win, "kalshi": r["home_mid"], "spread": r["spread"]}
            for name, (base, tilted) in fitted.items():
                state = (r["inning"], r["half"], r["before_outs"], r["before_bases"], row["score_diff"])
                row[f"{name}_base"] = round(base.win_prob(*state), 6)
                row[f"{name}_theta"] = round(tilted.win_prob(*state), 6)
            obs.append(row)
        if n % 500 == 0:
            print(f"  {n}/{len(games)} games")
    return obs, game_rows


def scores(p, y):
    p = np.clip(p, 1e-6, 1 - 1e-6)
    return (p - y) ** 2, -(y * np.log(p) + (1 - y) * np.log(1 - p))


def summarize(obs, forecasts, n_boot=1000, seed=0):
    """Brier and log loss per forecast, with game-level bootstrap intervals for the gap to Kalshi."""
    y = np.array([o["home_win"] for o in obs], float)
    games = np.array([o["gamePk"] for o in obs])
    ids, inverse = np.unique(games, return_inverse=True)
    per_game_n = np.bincount(inverse)
    rng = np.random.default_rng(seed)
    draws = rng.integers(0, len(ids), size=(n_boot, len(ids)))
    picks = np.stack([np.bincount(d, minlength=len(ids)) for d in draws])  # times each game is drawn
    kalshi_brier, _ = scores(np.array([o["kalshi"] for o in obs], float), y)
    out = {}
    for name in forecasts:
        brier, logloss = scores(np.array([o[name] for o in obs], float), y)
        gap = brier - kalshi_brier
        boot = (picks @ np.bincount(inverse, weights=gap)) / (picks @ per_game_n)
        out[name] = {"brier": brier.mean(), "log_loss": logloss.mean(), "brier_minus_kalshi": gap.mean(),
                     "gap_lo": np.percentile(boot, 2.5), "gap_hi": np.percentile(boot, 97.5)}
    return out


def movement(obs, name):
    """How closely the model's price tracks Kalshi's, in level and in changes within a game."""
    m = np.array([o[name] for o in obs], float)
    k = np.array([o["kalshi"] for o in obs], float)
    games = np.array([o["gamePk"] for o in obs])
    gap = np.abs(m - k)
    same_game = games[1:] == games[:-1]            # consecutive observations in one game
    dm, dk = np.diff(m)[same_game], np.diff(k)[same_game]
    big = np.abs(dm) >= 0.05
    return {"mean_abs_gap": gap.mean(), "median_abs_gap": np.median(gap),
            "within_2c": (gap <= 0.02).mean(), "within_5c": (gap <= 0.05).mean(),
            "changes": len(dm), "change_corr": np.corrcoef(dm, dk)[0, 1],
            "change_slope": np.polyfit(dm, dk, 1)[0], "big_moves": int(big.sum()),
            "big_same_direction": (np.sign(dm[big]) == np.sign(dk[big])).mean()}


def calibration(obs, name, bins=10):
    p = np.array([o[name] for o in obs], float)
    y = np.array([o["home_win"] for o in obs], float)
    edges = np.linspace(0, 1, bins + 1)
    which = np.clip(np.digitize(p, edges) - 1, 0, bins - 1)
    return [(edges[b], edges[b + 1], int((which == b).sum()), p[which == b].mean(), y[which == b].mean())
            for b in range(bins) if (which == b).any()]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--transitions", type=Path, nargs="+", required=True)
    parser.add_argument("--eval-batch", type=Path, required=True)
    parser.add_argument("--out", type=Path, default=Path("results/evaluation"))
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)

    _, _, windows = fit_windows(args.transitions)
    models = {}
    for name, C in windows.items():
        M = normalize(C)
        RE = run_expectancy(M)
        models[name] = (M, RE, WinModel(M, 0.0, RE), *theta_grid(M))
    print(f"Windows: {', '.join(models)}")
    obs, game_rows = observations(args.eval_batch, models)
    write_csv(args.out / "observations.csv", obs, list(obs[0]))
    write_csv(args.out / "games.csv", game_rows, list(game_rows[0]))

    forecasts = ["kalshi"] + [f"{w}_{kind}" for w in models for kind in ("base", "theta")]
    report = {}
    lines = ["# Evaluation: Markov chain vs Kalshi", "",
             "Brier score = mean squared error of the probability against the 0/1 outcome (lower is better). "
             "Gap = model Brier - Kalshi Brier; the 95% interval resamples whole games. "
             "**Earlier** marks windows trained only on seasons before the evaluation season.", ""]
    for season in sorted({o["season"] for o in obs}) + ["all"]:
        subset = [o for o in obs if season == "all" or o["season"] == season]
        result = summarize(subset, forecasts)
        report[season] = result
        lines += [f"## Evaluation season {season}: {len({o['gamePk'] for o in subset}):,} games, "
                  f"{len(subset):,} observations", "",
                  "| Forecast | Earlier | Brier | Log loss | Gap vs Kalshi (95% CI) |", "|---|---|---|---|---|"]
        for name in forecasts:
            r = result[name]
            window = name.rsplit("_", 1)[0]
            earlier = ("" if name == "kalshi" or season == "all" else
                       "yes" if max(WINDOWS[window]) < season else "no")
            gap = "" if name == "kalshi" else f"{r['brier_minus_kalshi']:+.4f} ({r['gap_lo']:+.4f}, {r['gap_hi']:+.4f})"
            lines.append(f"| {name} | {earlier} | {r['brier']:.4f} | {r['log_loss']:.4f} | {gap} |")
        lines.append("")

    main_model = "2023-26_theta" if "2023-26" in models else forecasts[-1]
    lines += [f"## By inning (all seasons): Kalshi vs {main_model}", "",
              "| Innings | Observations | Kalshi Brier | Model Brier | Gap (95% CI) |", "|---|---|---|---|---|"]
    for label, lo, hi in INNING_GROUPS:
        subset = [o for o in obs if lo <= o["inning"] <= hi]
        if subset:
            r = summarize(subset, ["kalshi", main_model])
            g = r[main_model]
            lines.append(f"| {label} | {len(subset):,} | {r['kalshi']['brier']:.4f} | {g['brier']:.4f} | "
                         f"{g['brier_minus_kalshi']:+.4f} ({g['gap_lo']:+.4f}, {g['gap_hi']:+.4f}) |")
    mv = movement(obs, main_model)
    report["movement"] = mv
    lines += ["", f"## Price movement (all seasons): {main_model} vs Kalshi at the same plate appearance", "",
              "| Measure | Value |", "|---|---|",
              f"| Mean / median absolute gap | {100 * mv['mean_abs_gap']:.1f}¢ / {100 * mv['median_abs_gap']:.1f}¢ |",
              f"| Share within 2¢ / 5¢ | {mv['within_2c']:.0%} / {mv['within_5c']:.0%} |",
              f"| Correlation of changes between consecutive observations (n = {mv['changes']:,}) | {mv['change_corr']:.3f} |",
              f"| Slope of Kalshi change on model change | {mv['change_slope']:.3f} |",
              f"| When the model moves ≥5¢ (n = {mv['big_moves']:,}), Kalshi moves the same way | {mv['big_same_direction']:.1%} |"]
    lines += ["", "## Calibration (all seasons)", "",
              "Within each forecast bin: mean forecast vs observed home win rate.", "",
              "| Bin | Kalshi n | Kalshi mean | Kalshi actual | Model n | Model mean | Model actual |",
              "|---|---|---|---|---|---|---|"]
    kal, mod = calibration(obs, "kalshi"), {b[0]: b for b in calibration(obs, main_model)}
    for lo, hi, n, mean, actual in kal:
        m = mod.get(lo, (lo, hi, 0, float("nan"), float("nan")))
        lines.append(f"| {lo:.1f}-{hi:.1f} | {n:,} | {mean:.3f} | {actual:.3f} | {m[2]:,} | {m[3]:.3f} | {m[4]:.3f} |")
    (args.out / "EVALUATION.md").write_text("\n".join(lines) + "\n")
    (args.out / "summary.json").write_text(json.dumps(report, indent=1, default=float) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    main()

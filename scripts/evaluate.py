"""Score Markov-chain win probabilities and Kalshi midpoints on aligned plate appearances.

Granularity: one observation per eligible plate appearance (PA), taken just before that PA's first
pitch. The model is re-evaluated at every PA from the game state at that moment; Kalshi's price is the
bid-ask midpoint of the last 1-minute candle that ended before the first pitch (age <= 60 s, spread
<= 5 cents, and after the previous play's state change). Nothing is averaged over clock time or over a
season before scoring. The error measures are defined in src/mlb_kalshi/metrics.py.

For each training window, the baseline matrix gives a no-θ forecast. A θ forecast uses the θ that
makes the first-pitch home win probability equal the game's last pregame Kalshi midpoint.

A window is "strictly earlier" for an evaluation season when all its seasons precede it; only
those pairs support claims about matching the market in real time. The `earlier_*` forecasts use,
for each game, the largest strictly-earlier window (2023-24 for 2025 games, 2023-25 for 2026 games).

    python -m scripts.evaluate --transitions <csv> [<csv> ...] --eval-batch <batch root> --out results/evaluation

Outputs: EVALUATION.md, summary.json, games.csv (one row per game, with per-game MSPE),
observations.csv (every forecast at every PA; large, not committed) and predictions_by_pa.csv.gz
(the committed subset: Kalshi, the strictly-earlier forecasts, and the 2023-26 forecasts).
"""

import argparse
import csv
import gzip
import io
import json
from pathlib import Path

import numpy as np

from scripts.fit_baselines import WINDOWS, fit_windows
from src.mlb_kalshi.alignment import align_pa, home_candles
from src.mlb_kalshi.game_state import reconstruct
from src.mlb_kalshi.kalshi import iso_ts, write_csv
from src.mlb_kalshi.metrics import (bootstrap_gap, game_bootstrap, game_weighted_mspe, log_loss,
                                    mean_squared_difference, per_game_mspe, squared_errors)
from src.mlb_kalshi.model import WinModel, normalize, run_expectancy, solve_theta, theta_grid

INNING_GROUPS = [("1-3", 1, 3), ("4-6", 4, 6), ("7-9", 7, 9), ("10+", 10, 99)]
COMMITTED_COLUMNS = ["gamePk", "season", "pa_index", "inning", "half", "outs", "bases", "score_diff",
                     "first_pitch_utc", "quote_end_utc", "quote_age_seconds", "spread", "home_win",
                     "kalshi", "earlier_window", "earlier_base", "earlier_theta",
                     "2023-26_base", "2023-26_theta"]


def read_rows(path):
    with path.open(encoding="utf-8-sig", newline="") as source:
        return list(csv.DictReader(source))


def earlier_window(season, names):
    """Largest training window whose seasons all precede `season` (ties: the most recent)."""
    options = [w for w in names if max(WINDOWS[w]) < season]
    return max(options, key=lambda w: (len(WINDOWS[w]), max(WINDOWS[w]))) if options else None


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
        prior = earlier_window(season, models)
        game_row = {"gamePk": pk, "season": season, "home_win": home_win, "pregame_mid": pregame,
                    "innings": len(feed["liveData"]["linescore"]["innings"]), "observations": len(aligned),
                    "earlier_window": prior or ""}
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
                   "first_pitch_utc": r["first_pitch_utc"], "quote_end_utc": r["quote_end_utc"],
                   "quote_age_seconds": round(r["quote_age_seconds"], 1),
                   # Prices are whole half-cents; rounding only strips floating-point noise.
                   "home_win": home_win, "kalshi": round(r["home_mid"], 4), "spread": round(r["spread"], 4),
                   "earlier_window": prior or ""}
            state = (r["inning"], r["half"], r["before_outs"], r["before_bases"], row["score_diff"])
            for name, (base, tilted) in fitted.items():
                row[f"{name}_base"] = round(base.win_prob(*state), 6)
                row[f"{name}_theta"] = round(tilted.win_prob(*state), 6)
            if prior:
                row["earlier_base"], row["earlier_theta"] = row[f"{prior}_base"], row[f"{prior}_theta"]
            obs.append(row)
        if n % 500 == 0:
            print(f"  {n}/{len(games)} games")
    return obs, game_rows


def column(obs, name):
    return np.array([o[name] for o in obs], float)


def summarize(obs, forecasts, n_boot=1000, seed=0):
    """MSPE (Brier), game-weighted MSPE, log loss, and RMS difference from Kalshi for each forecast,
    with a game-bootstrap 95% interval for MSPE(forecast) - MSPE(Kalshi)."""
    y = column(obs, "home_win")
    games = [o["gamePk"] for o in obs]
    plan = game_bootstrap(games, n_boot, seed)
    kalshi = column(obs, "kalshi")
    kalshi_err = squared_errors(kalshi, y)
    out = {}
    for name in forecasts:
        p = column(obs, name)
        err = squared_errors(p, y)
        gap, lo, hi = bootstrap_gap(err, kalshi_err, plan)
        out[name] = {"brier": float(err.mean()), "mspe_game_weighted": game_weighted_mspe(p, y, games),
                     "log_loss": log_loss(p, y), "rms_diff_vs_kalshi": mean_squared_difference(p, kalshi) ** 0.5,
                     "brier_minus_kalshi": gap, "gap_lo": lo, "gap_hi": hi, "observations": len(obs)}
    return out


def movement(obs, name):
    """How closely the model's price tracks Kalshi's, in level and in changes within a game."""
    m, k = column(obs, name), column(obs, "kalshi")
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


def timing(obs):
    """Clock time between consecutive observations in one game, and quote ages."""
    t = np.array([iso_ts(o["first_pitch_utc"]) for o in obs])
    games = np.array([o["gamePk"] for o in obs])
    same_game = games[1:] == games[:-1]
    between = np.diff(t)[same_game]
    per_game = np.unique(games, return_counts=True)[1]
    ages = column(obs, "quote_age_seconds")
    return {"games": len(per_game), "observations": len(obs),
            "per_game_mean": per_game.mean(), "per_game_median": float(np.median(per_game)),
            "per_game_min": int(per_game.min()), "per_game_max": int(per_game.max()),
            "seconds_between_median": float(np.median(between)),
            "seconds_between_p10": float(np.percentile(between, 10)),
            "seconds_between_p90": float(np.percentile(between, 90)),
            "quote_age_median": float(np.median(ages))}


def calibration(obs, name, bins=10):
    p, y = column(obs, name), column(obs, "home_win")
    edges = np.linspace(0, 1, bins + 1)
    which = np.clip(np.digitize(p, edges) - 1, 0, bins - 1)
    return [(edges[b], edges[b + 1], int((which == b).sum()), p[which == b].mean(), y[which == b].mean())
            for b in range(bins) if (which == b).any()]


def write_committed(path, obs):
    """Deterministic gzip (mtime 0) of the forecast columns worth keeping in git."""
    text = io.StringIO()
    writer = csv.DictWriter(text, fieldnames=COMMITTED_COLUMNS, extrasaction="ignore", lineterminator="\n")
    writer.writeheader()
    writer.writerows(obs)
    with path.open("wb") as raw, gzip.GzipFile(fileobj=raw, mode="wb", mtime=0) as dest:
        dest.write(text.getvalue().encode("utf-8"))


def fmt_row(name, r, earlier):
    gap = "" if name == "kalshi" else f"{r['brier_minus_kalshi']:+.4f} ({r['gap_lo']:+.4f}, {r['gap_hi']:+.4f})"
    rms = "" if name == "kalshi" else f"{100 * r['rms_diff_vs_kalshi']:.1f}¢"
    return (f"| {name} | {earlier} | {r['brier']:.4f} | {r['mspe_game_weighted']:.4f} | {r['log_loss']:.4f} | "
            f"{rms} | {gap} |")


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
    write_csv(args.out / "observations.csv", obs, list(dict.fromkeys(k for o in obs for k in o)))
    write_committed(args.out / "predictions_by_pa.csv.gz", obs)

    main_model = "2023-26_theta" if "2023-26" in models else f"{list(models)[-1]}_theta"
    y_all, g_all = column(obs, "home_win"), [o["gamePk"] for o in obs]
    per_game = {"kalshi": per_game_mspe(column(obs, "kalshi"), y_all, g_all),
                main_model: per_game_mspe(column(obs, main_model), y_all, g_all)}
    with_earlier = [o for o in obs if o["earlier_window"]]
    if with_earlier:
        per_game["earlier_theta"] = per_game_mspe(column(with_earlier, "earlier_theta"),
                                                  column(with_earlier, "home_win"),
                                                  [o["gamePk"] for o in with_earlier])
    for row in game_rows:
        for name, values in per_game.items():
            value = values.get(row["gamePk"])
            row[f"mspe_{name}"] = "" if value is None else round(value, 6)
    write_csv(args.out / "games.csv", game_rows, list(dict.fromkeys(k for r in game_rows for k in r)))

    window_forecasts = [f"{w}_{kind}" for w in models for kind in ("base", "theta")]
    report = {}
    lines = ["# Evaluation: Markov chain vs Kalshi", "",
             "One observation = one plate appearance, scored just before its first pitch. For forecast p and "
             "outcome Y (1 = home win), with N observations over G games:", "",
             "- **MSPE (Brier)** = (1/N) Σ_g Σ_j (p_gj − Y_g)², every plate appearance weighted equally.",
             "- **MSPE, game-weighted** = (1/G) Σ_g [(1/n_g) Σ_j (p_gj − Y_g)²], every game weighted equally.",
             "- **RMS diff vs Kalshi** = √[(1/N) Σ_g Σ_j (p_gj − k_gj)²], the typical distance from Kalshi's "
             "price k, in cents.",
             "- **Gap** = MSPE(forecast) − MSPE(Kalshi). The 95% interval resamples whole games (1,000 draws).", "",
             "Code: `src/mlb_kalshi/metrics.py`. **Earlier** marks windows trained only on seasons before the "
             "evaluation season. `earlier_*` uses, game by game, the largest such window (2023-24 for 2025 "
             "games, 2023-25 for 2026 games).", ""]
    tm = timing(obs)
    report["timing"] = tm
    lines += ["## Prediction timing", "",
              "| Measure | Value |", "|---|---|",
              f"| Games / observations | {tm['games']:,} / {tm['observations']:,} |",
              f"| Observations per game: mean (median; min–max) | {tm['per_game_mean']:.1f} "
              f"({tm['per_game_median']:.0f}; {tm['per_game_min']}–{tm['per_game_max']}) |",
              f"| Clock time between consecutive observations in a game: median (10th–90th percentile) | "
              f"{tm['seconds_between_median'] / 60:.1f} min ({tm['seconds_between_p10'] / 60:.1f}–"
              f"{tm['seconds_between_p90'] / 60:.1f} min) |",
              f"| Age of the Kalshi quote at the first pitch: median | {tm['quote_age_median']:.0f} s |", ""]

    header = ["| Forecast | Earlier | MSPE (Brier) | MSPE, game-weighted | Log loss | RMS diff vs Kalshi | "
              "Gap vs Kalshi (95% CI) |", "|---|---|---|---|---|---|---|"]
    for season in sorted({o["season"] for o in obs}) + ["all"]:
        subset = [o for o in obs if season == "all" or o["season"] == season]
        names = ["kalshi"] + (["earlier_base", "earlier_theta"] if all(o["earlier_window"] for o in subset) else [])
        names += window_forecasts
        result = summarize(subset, names)
        report[season] = result
        lines += [f"## Evaluation season {season}: {len({o['gamePk'] for o in subset}):,} games, "
                  f"{len(subset):,} observations", ""] + header
        for name in names:
            window = name.rsplit("_", 1)[0]
            earlier = ("" if name == "kalshi" or season == "all" else "yes" if name.startswith("earlier")
                       else "yes" if max(WINDOWS[window]) < season else "no")
            lines.append(fmt_row(name, result[name], earlier))
        lines.append("")

    lines += [f"## By inning (all seasons): Kalshi vs {main_model}", "",
              "| Innings | Observations | Kalshi MSPE | Model MSPE | Gap (95% CI) |", "|---|---|---|---|---|"]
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
    (args.out / "EVALUATION.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    (args.out / "summary.json").write_text(json.dumps(report, indent=1, default=float) + "\n")
    print(f"Wrote {args.out / 'EVALUATION.md'}")


if __name__ == "__main__":
    main()

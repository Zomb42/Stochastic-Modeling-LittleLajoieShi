#!/usr/bin/env python3
"""Reconstruct cached MLB games and audit conservative joins to Kalshi candles.

No network calls. Standard library for the audit; --plots requires matplotlib.
Game-event times are historical event timestamps, not feed receive timestamps.
"""

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path

from src.mlb_kalshi.alignment import align_pa, score_windows
from src.mlb_kalshi.collect import canonical_team
from src.mlb_kalshi.game_state import reconstruct
from src.mlb_kalshi.kalshi import iso_ts, normalize_candles, save_json, write_csv

ROOT = Path(__file__).resolve().parents[1]


def plot_game(out, feed, sample, candles, scoring, pa_aligned):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import matplotlib.dates as mdates
    from matplotlib.ticker import MaxNLocator
    home = feed["gameData"]["teams"]["home"]["abbreviation"]
    away = feed["gameData"]["teams"]["away"]["abbreviation"]
    first, last = iso_ts(sample["first_pitch_utc"]), iso_ts(sample["last_pitch_utc"])
    active = [c for c in candles if first - 600 <= c["end_period_ts"] <= last + 60]
    times = [datetime.fromtimestamp(c["end_period_ts"], timezone.utc) for c in active]
    def broken_values(field):
        # Do not bridge absent minutes with a continuous price line.
        xs, ys = [], []
        for i, c in enumerate(active):
            if i and c["end_period_ts"] - active[i-1]["end_period_ts"] > 60:
                xs.append(datetime.fromtimestamp(active[i-1]["end_period_ts"] + 1, timezone.utc));ys.append(float("nan"))
            xs.append(datetime.fromtimestamp(c["end_period_ts"], timezone.utc));ys.append(c[field])
        return xs, ys
    plt.rcParams.update({"font.size": 10, "axes.spines.top": False, "axes.spines.right": False})
    fig, axes = plt.subplots(3, 1, figsize=(12, 7.5), sharex=True, gridspec_kw={"height_ratios": [3, 1.3, 1.1]}, layout="constrained")
    for field, color, label, width in [("home_bid", "#94a3b8", "Home bid/ask proxy", .8),
                                      ("home_ask", "#94a3b8", None, .8),
                                      ("home_mid", "#1d4ed8", "Home midpoint proxy", 1.6)]:
        xs, ys = broken_values(field);axes[0].plot(xs, ys, color=color, lw=width, label=label)
    eligible = [r for r in pa_aligned if r["lag_seconds"] == 0 and r["eligible"]]
    axes[0].scatter([datetime.fromtimestamp(r["anchor_ts"], timezone.utc) for r in eligible],
                    [r["home_mid"] for r in eligible], s=12, color="#111827", alpha=.65,
                    label="Eligible pre-PA join (price sampled earlier)")
    for i, episode in enumerate(scoring):
        dt = datetime.fromtimestamp(episode["end_ts"], timezone.utc)
        color = "#15803d" if episode["scoring_side"] == "home" else "#b91c1c"
        for ax in axes:
            ax.axvline(dt, color=color, alpha=.3, lw=.8)
        axes[0].text(dt, .96 - .09 * (i % 3), f"{i+1}", color=color, fontsize=8,
                     transform=axes[0].get_xaxis_transform(), ha="center")
    axes[0].set_ylim(-.03, 1.06);axes[0].set_ylabel(f"{home} win-price proxy")
    axes[0].legend(loc="lower left", fontsize=8, ncol=2)
    axes[0].set_title(f"{sample['date']}  {away} at {home} | cached event-time audit", loc="left", fontweight="bold")
    st = [datetime.fromtimestamp(first - 600, timezone.utc)] + [datetime.fromtimestamp(e["end_ts"], timezone.utc) for e in scoring] + [datetime.fromtimestamp(last, timezone.utc)]
    for side, color, team in [("home", "#1d4ed8", home), ("away", "#d97706", away)]:
        values = [0] + [e[side + "_score_after"] for e in scoring] + [feed["liveData"]["linescore"]["teams"][side]["runs"]]
        axes[1].step(st, values, where="post", color=color, label=team)
    axes[1].set_ylabel("Runs");axes[1].yaxis.set_major_locator(MaxNLocator(integer=True));axes[1].legend(loc="upper left", ncol=2, fontsize=8)
    axes[2].plot(times, [100*c["spread"] for c in active], color="#475569", lw=1)
    axes[2].axhline(5, color="#b45309", ls="--", lw=.8, label="5-cent audit threshold")
    axes[2].set_ylabel("Spread (cents)");axes[2].legend(loc="upper left", fontsize=8)
    axes[2].xaxis.set_major_formatter(mdates.DateFormatter("%H:%M", tz=timezone.utc))
    axes[2].set_xlabel("UTC time | numbered lines: scoring event end; green=home, red=away; no clock offsets fitted")
    for ax in axes:
        ax.grid(alpha=.15)
        ax.set_xlim(datetime.fromtimestamp(first - 600, timezone.utc), datetime.fromtimestamp(last + 60, timezone.utc))
    fig.savefig(out / (sample["date"] + "_timeline.png"), dpi=160)
    plt.close(fig)


def report(out, results, totals):
    lines = ["# MLB game-state and market alignment audit", "",
        "Six complete games reconstructed from the saved October 27, 2026 API snapshot. "
        "This validates historical event-time alignment, not real-time feed delivery or latency arbitrage.", "",
        "## Reconstruction and conservative joins", "",
        "Runner movements were processed in event-index order. Multiple movements of one runner within "
        "an event were collapsed to the final destination. Scores, outs, and occupied bases were checked "
        "against MLB after every plate appearance; final scores were checked against linescores.", "",
        "The decision anchor is the first pitch of each plate appearance (PA). A quote must end strictly "
        "before that anchor. An eligible join also requires that the candle endpoint is after the preceding "
        "PA finished and after any further recorded state change before the first pitch, with quote age "
        "at most 60 seconds and a positive spread no wider than 5 cents. Candle existence alone does not "
        "establish quote freshness. This rule is deliberately stricter than a generic backward join.", "",
        "| Game date | Away at home | PAs checked | Score/base/out mismatches | Backward joins within 60s | Same recorded state within 60s | Eligible at <=5c spread | Scoring episodes |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for r in results:
        z = r["lags"]["0"]
        lines.append(f"| {r['date']} | {r['away']} at {r['home']} | {r['plate_appearances']} | 0 | {z['age_ok']} | {z['same_state_and_age_ok']} | {z['eligible']} | {r['scoring_episodes']} |")
    lines += ["", f"Across all games: **{totals['plate_appearances']} plate appearances**, "
              f"**{totals['scoring_episodes']} scoring episodes**, and **zero** score/base/out reconstruction mismatches. "
              "Timestamp-order warnings, if any, are reported separately in `summary.json`.", "",
        "### Lag sensitivity", "",
        "The same backward-join rules were repeated with fixed 30- and 60-second safety lags. "
        "The state at the decision time is still required to have existed at the earlier quote endpoint. "
        "This tests sample loss under conservative timing, not the optimal latency offset.", "",
        "| Safety lag | Age-qualified candidates | Same-state candidates | Eligible with spread filter |",
        "| --- | ---: | ---: | ---: |"]
    for lag, count in totals["lags"].items():
        lines.append(f"| {lag}s | {count['age_ok']} | {count['same_state_and_age_ok']} | {count['eligible']} |")
    lines += ["", "## Scoring-event inspection", "",
        "Every run-producing event was identified from reconstructed score changes, including mid-PA "
        "runs that MLB's PA-level `isScoringPlay` flag can omit. Each episode has diagnostic windows: "
        "the last candle strictly before the event starts, and the first candle ending at least 0, 60, "
        "or 120 seconds after the event ends. Intervening state changes and other scoring episodes are "
        "counted in the CSV. These windows can combine several pieces of baseball news; they are not "
        "causal price-impact estimates or evidence of exploitable market delay.", "",
        "Home prices use the sampled contract's YES quotes when it is the home team; otherwise "
        "`home_bid = 1 - away_ask` and `home_ask = 1 - away_bid`. This is the NO side of that contract, "
        "not an independently observed second team's order book.", ""]
    for r in results:
        lines += [f"### {r['date']}: {r['away']} at {r['home']}", "",
            f"![Complete game timeline]({r['date']}_timeline.png)", "",
            "Times below are UTC event-end timestamps. Scores are away-home. Price changes compare "
            "the last pre-event candle with the first candle ending at least 60 seconds after event end.", "",
            "| Episode | UTC end | Inning | Event | Score | Home midpoint before -> after | Quote quality | Other state changes |",
            "| --- | --- | --- | --- | --- | --- | --- | ---: |"]
        for w in r["scoring_windows"]:
            if w["post_wait_seconds"] != 60:
                continue
            fmt = lambda v: f"{v:.3f}" if v is not None else "missing"
            quality = "passes" if w["quote_quality_ok"] else "wide / stale / missing"
            lines.append(f"| {w['episode_number']} | {w['event_end_utc'][11:19]} | {w['half']} {w['inning']} | {w['event']} | {w['away_score_after']}-{w['home_score_after']} | {fmt(w['pre_home_mid'])} -> {fmt(w['post_home_mid'])} | {quality} | {w['other_state_changes_before_post_quote']} |")
    lines += ["", "## Interpretation and remaining limits", "",
        "The audit establishes a reproducible same-state subset for minute-resolution calibration. "
        "A plain nearest-prior quote is insufficient when the previous play ended after that quote. "
        "Such rows remain in the diagnostic CSV but are excluded from the eligible subset. "
        "This selection favors longer breaks and can change the state distribution; report selection "
        "rates by inning/state and repeat the analysis with alternative evaluation designs.", "",
        "Final historical feeds can contain revisions. Neither source supplies the receive-time records "
        "needed to prove when a particular observer learned an event. Events also occupy time intervals, "
        "and minute candles cannot resolve individual pitches. No empirical clock shift was fitted. "
        "The six audited games do not cover extra innings, walk-offs, suspended games, or ambiguous "
        "doubleheaders; those cases require separate checks before expanding the sample.", "",
        "Use the calibration/forecast comparison as the primary study. Price response around events is "
        "a secondary descriptive analysis. Profitable latency arbitrage would need higher-resolution "
        "quotes, contemporaneous receive timestamps, executable size, and fee/latency modeling, and "
        "is not a required outcome.", "",
        "## Reproduce", "", "```bash", "python -m scripts.audit_alignment --plots", "```", "",
        "The audit uses cached inputs in `data/`; it makes no network calls. "
        "CSV/JSON generation uses the standard library; plots require matplotlib. "
        "`pa_market_alignment.csv` includes diagnostic outcome columns with `_after` suffixes; "
        "they must never be used as prediction inputs. `game_events.csv` contains event-by-event "
        "reconstructed states, and `scoring_event_windows.csv` contains all inspection windows."]
    (out / "ALIGNMENT_AUDIT.md").write_text("\n".join(lines) + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inputs", type=Path, default=ROOT / "data")
    parser.add_argument("--out", type=Path, default=ROOT / "results" / "pilot_alignment")
    parser.add_argument("--plots", action="store_true")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    samples = json.loads((args.inputs / "pilot" / "summary.json").read_text())["mlb_price_samples"]
    results, all_pa, all_events, all_windows = [], [], [], []
    for sample in samples:
        prefix = sample["date"].replace("-", "")
        feed = json.loads((args.inputs / "pilot" / "raw" / (prefix + "_feed.json")).read_text())
        pa_rows, events, scoring, problems = reconstruct(feed)
        home = feed["gameData"]["teams"]["home"]["abbreviation"]
        away = feed["gameData"]["teams"]["away"]["abbreviation"]
        contract_team = canonical_team(sample["ticker"].rsplit("-", 1)[1])
        if contract_team not in (home, away):
            raise ValueError("Contract and MLB feed teams disagree")
        candles = normalize_candles(json.loads((args.inputs / "pilot" / "raw" / (prefix + "_candles.json")).read_text())["candlesticks"])
        for candle in candles:
            if candle["yes_bid"] is None or candle["yes_ask"] is None:
                raise ValueError("Sample has null quotes; add explicit filtering")
            if contract_team == home:
                candle["home_bid"], candle["home_ask"] = candle["yes_bid"], candle["yes_ask"]
            else:
                candle["home_bid"], candle["home_ask"] = 1 - candle["yes_ask"], 1 - candle["yes_bid"]
            candle["home_mid"] = (candle["home_bid"] + candle["home_ask"]) / 2
        aligned = [row for lag in [0, 30, 60] for row in align_pa(pa_rows, candles, lag)]
        for row in aligned:
            if row["quote_end_ts"] is not None and not row["quote_end_ts"] < row["anchor_ts"] - row["lag_seconds"]:
                raise ValueError("Join used a future candle")
            if row["eligible"] and row["state_ready_ts"] is not None and row["quote_end_ts"] < row["state_ready_ts"]:
                raise ValueError("Eligible join uses an outdated state")
        windows = score_windows(scoring, events, candles)
        ids = {"date": sample["date"], "game_pk": sample["gamePk"], "ticker": sample["ticker"],
               "home_team": home, "away_team": away}
        all_pa += [{**ids, **row} for row in aligned]
        all_events += [{**ids, **row} for row in events]
        all_windows += [{**ids, **row} for row in windows]
        lags = {}
        for lag in [0, 30, 60]:
            rows = [r for r in aligned if r["lag_seconds"] == lag]
            lags[str(lag)] = {"candidates": len(rows), "age_ok": sum(r["age_ok"] for r in rows),
                "same_state_and_age_ok": sum(r["age_ok"] and r["same_recorded_state"] for r in rows),
                "eligible": sum(r["eligible"] for r in rows)}
        result = {**ids, "home": home, "away": away, "plate_appearances": len(pa_rows),
            "events": len(events), "reconstruction_mismatches": 0, "scoring_episodes": len(scoring),
            "scoring_episodes_without_pa_flag": sum(not s["pa_scoring_flag"] for s in scoring),
            "timestamp_warnings": problems, "lags": lags, "scoring_windows": windows}
        results.append(result)
        if args.plots:
            plot_game(args.out, feed, sample, candles, scoring, aligned)
        print(sample["date"], "PAs", len(pa_rows), "scoring", len(scoring), "lags", lags, "warnings", problems)
    totals = {"games": len(results), "plate_appearances": sum(r["plate_appearances"] for r in results),
              "scoring_episodes": sum(r["scoring_episodes"] for r in results),
              "scoring_episodes_without_pa_flag": sum(r["scoring_episodes_without_pa_flag"] for r in results),
              "timestamp_warning_count": sum(len(r["timestamp_warnings"]) for r in results),
              "lags": {str(lag): {key: sum(r["lags"][str(lag)][key] for r in results)
                         for key in ["candidates", "age_ok", "same_state_and_age_ok", "eligible"]} for lag in [0, 30, 60]}}
    for name, rows in [("pa_market_alignment.csv", all_pa), ("game_events.csv", all_events),
                        ("scoring_event_windows.csv", all_windows)]:
        if rows:
            write_csv(args.out / name, rows, list(rows[0]))
    save_json(args.out / "summary.json", {"totals": totals, "games": results})
    report(args.out, results, totals)
    print("TOTAL", json.dumps(totals))


if __name__ == "__main__":
    main()

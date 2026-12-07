#!/usr/bin/env python3
"""Collect public MLB catalogs, play feeds, and Kalshi price samples.

Python standard library only; all network operations are public GET requests.
Responses are cached. Use a new --out directory to take a fresh snapshot.

From the repository root:
  Select both games.csv files with python -m scripts.select_games --help.
  Training downloads MLB feeds for the IDs in training/games.csv.
    python -m src.mlb_kalshi.collect --training
  Evaluation reads evaluation/games.csv and downloads MLB feeds and Kalshi prices.
    python -m src.mlb_kalshi.collect --evalutations
"""

import argparse
import json
import os
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlencode

from .kalshi import (
    BASE, candle_summary, download, iso_ts, normalize_candles, save_json, utc_iso, write_csv,
)


def canonical_team(code):
    return {"ARI": "AZ", "WSN": "WSH", "OAK": "ATH"}.get(code, code)


def matchup_key(date, teams):
    return date, tuple(sorted(canonical_team(t) for t in teams))


def event_date(event):
    token = event.split("-")[1][:7]
    months = dict(zip(
        ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"],
        range(1, 13),
    ))
    return f"20{token[:2]}-{months[token[2:5]]:02d}-{token[5:7]}"


DATA = Path(__file__).resolve().parents[2] / "data"


def batch_json(path, url):
    if path.exists():
        return json.loads(path.read_bytes())
    payload = download(url)
    result = json.loads(payload)
    path.parent.mkdir(parents=True, exist_ok=True)
    pending = path.with_suffix(".part")
    pending.write_bytes(payload)
    pending.replace(path)
    return result


def collect_batch(args):
    import csv

    folder = args.out / args.mode
    raw = folder / "raw"
    raw.mkdir(parents=True, exist_ok=True)
    manifest = folder / "games.csv"
    with (args.games or manifest).open(encoding="utf-8-sig", newline="") as source:
        games = list(csv.DictReader(source))
    for g in games:
        g["gamePk"] = int(g["gamePk"])
    if args.mode == "evaluation":
        matches = json.loads((DATA / "catalog/mlb_outcome_checked_matches.json").read_bytes())
        verified = {(r["game"]["gamePk"], r["event_ticker"]) for r in matches["matched"]}
        for g in games:
            if (g["gamePk"], g["ticker"].rsplit("-", 1)[0]) not in verified:
                raise ValueError(f"Game and event missing from verified catalog: {g}")
    if not games or len({g["gamePk"] for g in games}) != len(games):
        raise ValueError("Select at least one game and only one contract per game")
    other = "training" if args.mode == "evaluation" else "evaluation"
    other_manifest = args.out / other / "games.csv"
    if other_manifest.exists():
        with other_manifest.open(encoding="utf-8-sig", newline="") as source:
            other_ids = {int(row["gamePk"]) for row in csv.DictReader(source)}
        if other_ids.intersection(g["gamePk"] for g in games) and not args.allow_overlap:
            raise ValueError("Training and evaluation lists share a game (pass --allow-overlap to permit)")
    if args.games and args.games.resolve() != manifest.resolve():
        if manifest.exists():
            raise ValueError("Use the batch's existing games.csv or a new --out directory")
        write_csv(manifest, games, list(games[0]))
    quotes = []
    for game in games:
        pk = game["gamePk"]
        shared = args.out / other / "raw" / f"{pk}_feed.json"
        if args.allow_overlap and shared.exists() and not (raw / shared.name).exists():
            os.link(shared, raw / shared.name)  # same file, no second download or copy
        feed = batch_json(raw / f"{pk}_feed.json", f"https://statsapi.mlb.com/api/v1.1/game/{pk}/feed/live")
        if feed["gamePk"] != pk or feed["gameData"]["status"]["abstractGameState"] != "Final":
            raise ValueError(f"Expected final MLB feed for {pk}")
        if args.mode == "training":
            continue
        plays = feed["liveData"]["plays"]["allPlays"]
        first = min(iso_ts(e["startTime"]) for play in plays for e in play["playEvents"]
                    if e.get("isPitch") and e.get("startTime"))
        end = int(iso_ts(plays[-1]["about"]["endTime"])) + 120
        ticker = game["ticker"]
        teams = feed["gameData"]["teams"]
        side = canonical_team(ticker.rsplit("-", 1)[1])
        if side not in [t["abbreviation"] for t in teams.values()]:
            raise ValueError(f"Invalid contract team for {pk}: {ticker}")
        query = urlencode({"start_ts": int(first) - 86400, "end_ts": end, "period_interval": 1})
        path = raw / f"{pk}_{ticker}_candles.json"
        if path.exists():
            payload = json.loads(path.read_bytes())
        else:
            from urllib.error import HTTPError
            payload = None
            for route in [f"/historical/markets/{ticker}", f"/series/KXMLBGAME/markets/{ticker}"]:
                try:
                    payload = json.loads(download(BASE + route + "/candlesticks?" + query))
                except HTTPError as error:
                    if error.code == 404 and route.startswith("/historical"):
                        continue
                    if error.code == 404 and payload is not None:
                        # Historical market exists but has no candles (sparse early 2025 markets).
                        save_json(path, payload)
                        break
                    raise
                if payload["candlesticks"] or route.startswith("/series"):
                    save_json(path, payload)
                    break
        candles = normalize_candles(payload["candlesticks"])
        pre = [c for c in candles if first - 86400 <= c["end_period_ts"] < first
               and c["yes_bid"] is not None and c["yes_ask"] is not None
               and 0 <= c["yes_bid"] < c["yes_ask"] <= 1]
        q = pre[-1] if pre else None
        home_mid = q["midpoint"] if q else None
        if q and side != teams["home"]["abbreviation"]:
            home_mid = 1 - home_mid
        quotes.append({"gamePk": pk, "ticker": ticker, "first_pitch_utc": utc_iso(first),
                       "quote_end_utc": q["end_period_utc"] if q else None,
                       "age_seconds": first - q["end_period_ts"] if q else None,
                       "spread": q["spread"] if q else None, "home_midpoint": home_mid,
                       "in_game_candles": sum(first <= c["end_period_ts"] <= end-120 for c in candles)})
    if quotes:
        write_csv(folder / "pregame_quotes.csv", quotes, list(quotes[0]))
    print(f"Collected {len(games)} {args.mode} games in {folder}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=Path(__file__).resolve().parents[2] / "data")
    parser.add_argument("--seed-cache", type=Path, help="Optional directory of previously fetched responses")
    parser.add_argument("mode", nargs="?", choices=["pilot", "training", "evaluation"])
    parser.add_argument("--games", type=Path, help="Optional input manifest for a new batch")
    parser.add_argument("--allow-overlap", action="store_true",
                        help="Permit games in both lists; evaluation reuses training feeds via hard links")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--training", dest="batch_mode", action="store_const", const="training")
    modes.add_argument("--evalutations", "--evaluations", dest="batch_mode", action="store_const", const="evaluation")
    args = parser.parse_args()
    if args.mode and args.batch_mode:
        parser.error("Specify a positional mode or a mode flag, not both")
    args.mode = args.batch_mode or args.mode or "pilot"
    if args.mode != "pilot":
        return collect_batch(args)
    out = args.out
    pilot = out / "pilot"
    catalog = out / "catalog"
    catalog_raw = catalog / "raw"
    catalog_raw.mkdir(parents=True, exist_ok=True)
    raw = pilot / "raw"
    raw.mkdir(parents=True, exist_ok=True)
    log = []

    def seed_path(path):
        if args.seed_cache:
            nested = args.seed_cache / path.relative_to(out)
            return nested if nested.exists() else args.seed_cache / path.name

    def cached(label, url, directory=raw):
        path = directory / f"{label}.json"
        seed = seed_path(path)
        if path.exists():
            data = json.loads(path.read_text())
            origin = "existing cache"
        elif seed and seed.exists():
            data = json.loads(seed.read_text())
            save_json(path, data)
            origin = "seed cache from earlier requests in this investigation"
        else:
            data = json.loads(download(url))
            save_json(path, data)
            origin = "public GET"
        log.append({"label": label, "url": url, "source": origin,
                    "accessed_at_utc": datetime.now(timezone.utc).isoformat()})
        return data

    catalogs, counts = {}, {}
    for series in ["KXMLBGAME", "MLBGAME"]:
        tiers = {}
        for tier, endpoint in [("live", "/markets"), ("historical", "/historical/markets")]:
            label = f"{series}_{tier}"
            path = catalog_raw / (label + ".json")
            seed = seed_path(path)
            params = {"series_ticker": series, "limit": 1000}
            if tier == "live":
                params["status"] = "settled"
            url = BASE + endpoint + "?" + urlencode(params)
            if path.exists() or (seed and seed.exists()):
                markets = cached(label, url, catalog_raw)
            else:
                markets, seen = [], set()
                while True:
                    page = json.loads(download(BASE + endpoint + "?" + urlencode(params)))
                    markets.extend(page["markets"])
                    cursor = page.get("cursor")
                    if not cursor:
                        break
                    if cursor in seen:
                        raise RuntimeError("Repeated catalog cursor")
                    seen.add(cursor)
                    params["cursor"] = cursor
                save_json(path, markets)
                log.append({"label": label, "url": url, "source": "fully paginated public GET"})
            tiers[tier] = {m["ticker"]: m for m in markets}
        unique = {**tiers["historical"], **tiers["live"]}
        catalogs[series] = unique
        events = {m["event_ticker"] for m in unique.values()}
        counts[series] = {
            "live_contracts": len(tiers["live"]), "historical_contracts": len(tiers["historical"]),
            "overlapping_contracts": len(tiers["live"].keys() & tiers["historical"].keys()),
            "unique_contracts": len(unique), "unique_events": len(events),
            "events_by_calendar_year": dict(Counter("20" + e.split("-")[1][:2] for e in events)),
            "earliest_event_date": min(map(event_date, events)) if events else None,
            "latest_event_date": max(map(event_date, events)) if events else None,
            "earliest_market_open": min((m["open_time"] for m in unique.values()), default=None),
        }
        print(series, json.dumps(counts[series]), flush=True)

    cutoff = cached("cutoff", BASE + "/historical/cutoff", catalog_raw)
    earliest_samples = []
    label = "mlb_oldest_game"
    ticker = "KXMLBGAME-25APR16ATLTOR-ATL"
    start, end = "2025-04-16T15:00:00Z", "2025-04-16T22:00:00Z"
    query = urlencode({"start_ts": int(iso_ts(start)), "end_ts": int(iso_ts(end)), "period_interval": 1})
    data = cached(label + "_candles", BASE + f"/historical/markets/{ticker}/candlesticks?" + query)
    rows = normalize_candles(data["candlesticks"])
    if rows:
        write_csv(pilot / (label + "_candles.csv"), rows, list(rows[0]))
    query = urlencode({"ticker": ticker, "min_ts": int(iso_ts(start)), "max_ts": int(iso_ts(end)), "limit": 1000})
    trades = cached(label + "_trades", BASE + "/historical/trades?" + query)
    earliest_samples.append({"label": label, "ticker": ticker, **candle_summary(rows),
                             "trade_rows": len(trades["trades"]),
                             "trades_incomplete": bool(trades.get("cursor"))})

    schedules = []
    teams = {}
    for year in [2025, 2026]:
        data = cached(f"mlb_teams_{year}", f"https://statsapi.mlb.com/api/v1/teams?sportId=1&season={year}", catalog_raw)
        teams.update({t["id"]: t["abbreviation"] for t in data["teams"]})
        schedules.append(cached(f"mlb_schedule_{year}",
            f"https://statsapi.mlb.com/api/v1/schedule?sportId=1&startDate={year}-01-01&endDate={year}-12-31", catalog_raw))
    by_pair = defaultdict(dict)
    for schedule in schedules:
        for date in schedule["dates"]:
            for game in date["games"]:
                if game["status"]["abstractGameState"] != "Final":
                    continue
                pair = [teams.get(game["teams"][side]["team"]["id"], "UNKNOWN") for side in ["home", "away"]]
                by_pair[matchup_key(game["officialDate"], pair)][game["gamePk"]] = game
    by_event = defaultdict(list)
    for market in catalogs["KXMLBGAME"].values():
        by_event[market["event_ticker"]].append(market)
    matched, ambiguous, unmatched = [], [], []
    for event, markets in by_event.items():
        candidates = list(by_pair[matchup_key(event_date(event),
            {m["ticker"].rsplit("-", 1)[1] for m in markets})].values())
        if len(candidates) == 1:
            matched.append({"event_ticker": event, "game": candidates[0]})
        elif len(candidates) > 1:
            ambiguous.append({"event_ticker": event, "games": candidates})
        else:
            unmatched.append(event)
    save_json(catalog / "mlb_schedule_matches.json", {"matched": matched, "ambiguous": ambiguous, "unmatched": unmatched})
    consistent, rejected = [], []
    for row in matched:
        game = row["game"]
        markets = by_event[row["event_ticker"]]
        if any(m.get("result") not in ("yes", "no") for m in markets):
            rejected.append({"event_ticker": row["event_ticker"], "reason": "nonbinary settlement"})
            continue
        home_score, away_score = (game["teams"][side].get("score") for side in ["home", "away"])
        if home_score is None or away_score is None or home_score == away_score:
            rejected.append({"event_ticker": row["event_ticker"], "reason": "no distinct final winner"})
            continue
        winner = teams[game["teams"]["home" if home_score > away_score else "away"]["team"]["id"]]
        if all((m["result"] == "yes") ==
               (canonical_team(m["ticker"].rsplit("-", 1)[1]) == winner) for m in markets):
            consistent.append(row)
        else:
            rejected.append({"event_ticker": row["event_ticker"], "reason": "market/schedule outcome mismatch"})
    save_json(catalog / "mlb_outcome_checked_matches.json", {"matched": consistent, "rejected": rejected})
    overlap = {
        "events_with_one_final_date_team_candidate": len(matched),
        "unique_mlb_game_ids_among_those_candidates": len({r["game"]["gamePk"] for r in matched}),
        "candidate_events_by_year": dict(Counter(r["game"]["season"] for r in matched)),
        "ambiguous_doubleheader_events": len(ambiguous), "unmatched_events": len(unmatched),
        "scalar_settlement_events": sum(any(m.get("result") == "scalar" for m in ms) for ms in by_event.values()),
        "binary_outcome_consistent_events": len(consistent),
        "binary_outcome_consistent_unique_games": len({r["game"]["gamePk"] for r in consistent}),
        "binary_outcome_consistent_unique_games_by_year": dict(Counter(year for year, game_id in {
            (r["game"]["season"], r["game"]["gamePk"]) for r in consistent})),
    }

    samples = []
    for date in ["2025-04-16", "2025-06-15", "2025-09-15", "2026-04-15", "2026-09-15", "2026-10-26"]:
        candidates = [r for r in matched if r["game"]["officialDate"] == date
            and all(m.get("result") in ["yes", "no"] for m in by_event[r["event_ticker"]])]
        if not candidates:
            continue
        if date == "2025-04-16":
            selection = next(r for r in candidates if r["game"]["gamePk"] == 778297)
        else:
            candidates.sort(key=lambda r: sum(float(m["volume_fp"]) for m in by_event[r["event_ticker"]]))
            selection = candidates[len(candidates) // 2]
        game = selection["game"]
        market = sorted(by_event[selection["event_ticker"]], key=lambda m: m["ticker"])[0]
        ticker = market["ticker"]
        print("Sampling", date, ticker, "MLB game", game["gamePk"], flush=True)
        prefix = date.replace("-", "")
        feed = cached(prefix + "_feed", f"https://statsapi.mlb.com/api/v1.1/game/{game['gamePk']}/feed/live")
        plays = feed["liveData"]["plays"]["allPlays"]
        pitches = [e for play in plays for e in play.get("playEvents", []) if e.get("isPitch")]
        starts = [iso_ts(e["startTime"]) for e in pitches if e.get("startTime")]
        ends = [iso_ts(e["endTime"]) for e in pitches if e.get("endTime")]
        first, last = min(starts), max(ends)
        archived = iso_ts(market["settlement_ts"]) < iso_ts(cutoff["market_settled_ts"])
        route = (f"/historical/markets/{ticker}/candlesticks" if archived
                 else f"/series/KXMLBGAME/markets/{ticker}/candlesticks")
        query = urlencode({"start_ts": int(first) - 1800, "end_ts": int(last) + 120, "period_interval": 1})
        data = cached(prefix + "_candles", BASE + route + "?" + query)
        rows = normalize_candles(data["candlesticks"])
        if rows:
            write_csv(pilot / (prefix + "_candles.csv"), rows, list(rows[0]))
        active = [c for c in rows if first <= c["end_period_ts"] <= last]
        expected = int(last // 60 - first // 60)
        sample = {
            "date": date, "event_ticker": selection["event_ticker"], "ticker": ticker,
            "gamePk": game["gamePk"], "game_type": game["gameType"],
            "selection": "earliest game" if date == "2025-04-16" else "median combined market volume on date",
            "first_pitch_utc": datetime.fromtimestamp(first, timezone.utc).isoformat(),
            "last_pitch_utc": datetime.fromtimestamp(last, timezone.utc).isoformat(),
            "plate_appearances": len(plays),
            "plate_appearances_with_start": sum(bool(p.get("about", {}).get("startTime")) for p in plays),
            "pitch_events": len(pitches), "pitch_events_with_start": len(starts),
            "expected_minute_endpoints": expected,
            "minute_coverage_fraction": len(active) / expected if expected else None,
            "in_game_candles": candle_summary(active),
        }
        samples.append(sample)
        print(json.dumps(sample), flush=True)
    wp = cached("mlb_oldest_wp", "https://statsapi.mlb.com/api/v1/game/778297/winProbability")
    overlap["oldest_sample_wp_rows"] = len(wp)
    overlap["oldest_sample_wp_rows_with_baseline"] = sum(p.get("homeTeamWinProbability") is not None for p in wp)
    play_rows = [{
        "at_bat_index": p.get("atBatIndex", p.get("about", {}).get("atBatIndex")),
        "inning": p["about"]["inning"], "half_inning": p["about"]["halfInning"],
        "start_time_utc": p["about"].get("startTime"),
        "end_time_utc": p["about"].get("endTime"), "result": p["result"]["event"],
        "home_score_after": p["result"]["homeScore"],
        "away_score_after": p["result"]["awayScore"], "outs_after": p["count"]["outs"],
        "home_wp_reported": p.get("homeTeamWinProbability"),
    } for p in wp]
    if play_rows:
        write_csv(pilot / "mlb_2025_04_16_plays.csv", play_rows, list(play_rows[0]))
    summary = {"checked_at_utc": datetime.now(timezone.utc).isoformat(), "catalogs": counts,
               "earliest_price_samples": earliest_samples, "mlb_schedule_overlap": overlap,
               "mlb_price_samples": samples}
    save_json(pilot / "summary.json", summary)
    save_json(pilot / "request_log.json", log)
    print("Saved", pilot / "summary.json", flush=True)


if __name__ == "__main__":
    main()

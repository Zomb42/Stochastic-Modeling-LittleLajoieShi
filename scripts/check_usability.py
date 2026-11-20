"""Check usability of the selected training and evaluation games in a batch."""

import argparse
import csv
import json
from pathlib import Path

from src.mlb_kalshi.alignment import align_pa
from src.mlb_kalshi.collect import canonical_team
from src.mlb_kalshi.game_state import reconstruct
from src.mlb_kalshi.kalshi import normalize_candles, write_csv


def read_rows(path):
    with path.open(encoding="utf-8-sig", newline="") as source:
        return list(csv.DictReader(source))


def check_batch(root):
    audit = []
    for mode in ("training", "evaluation"):
        folder = root / mode
        games = read_rows(folder / "games.csv")
        accepted = []
        if mode == "evaluation":
            quotes = {q["gamePk"]: q for q in read_rows(folder / "pregame_quotes.csv")}
        for game in games:
            pk = game["gamePk"]
            row = dict(mode=mode, gamePk=pk, reason="", usable=False, eligible_pa=0,
                       pregame_ok="", timing_warnings="")
            if mode == "evaluation":
                q = quotes[pk]
                row["pregame_ok"] = bool(q["home_midpoint"] and 0 < float(q["age_seconds"]) <= 60
                                         and 0 < float(q["spread"]) <= .05 + 1e-9)
            try:
                feed = json.loads((folder / "raw" / f"{pk}_feed.json").read_bytes())
                pas, _, _, warnings = reconstruct(feed)
                row["timing_warnings"] = len(warnings)
                if mode == "training":
                    if any(pa["anchor_ts"] is None for pa in pas):
                        raise ValueError("Missing first pitch")
                else:
                    ticker = game["ticker"]
                    path = folder / "raw" / f"{pk}_{ticker}_candles.json"
                    candles = normalize_candles(json.loads(path.read_bytes())["candlesticks"])
                    home = feed["gameData"]["teams"]["home"]["abbreviation"]
                    home_contract = canonical_team(ticker.rsplit("-", 1)[1]) == home
                    for candle in candles:
                        bid, ask = candle["yes_bid"], candle["yes_ask"]
                        if not home_contract:
                            bid, ask = (1 - ask if ask is not None else None,
                                        1 - bid if bid is not None else None)
                        candle.update(home_bid=bid, home_ask=ask,
                                      home_mid=(bid + ask)/2 if None not in (bid, ask) else None)
                    row["eligible_pa"] = sum(r["eligible"] for r in align_pa(pas, candles))
                    if not (row["eligible_pa"] and row["pregame_ok"]):
                        raise ValueError("missing qualifying pregame or in-game quote")
                row["usable"] = True
                accepted.append(game)
            except (ValueError, FileNotFoundError) as err:
                row["reason"] = str(err)
            audit.append(row)
        write_csv(folder / "usable_games.csv", accepted, list(games[0]))
        print(f"{mode}: {len(accepted)}/{len(games)} usable")
    write_csv(root / "usability.csv", audit, list(audit[0]))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inputs", type=Path, required=True)
    check_batch(parser.parse_args().inputs)

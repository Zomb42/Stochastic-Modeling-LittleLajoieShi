"""Check usability of the selected training and evaluation games in a batch."""

import argparse
import csv
import json
from pathlib import Path

from src.mlb_kalshi.alignment import align_pa, home_candles
from src.mlb_kalshi.game_state import reconstruct
from src.mlb_kalshi.kalshi import write_csv


def read_rows(path):
    with path.open(encoding="utf-8-sig", newline="") as source:
        return list(csv.DictReader(source))


def check_batch(root):
    audit = []
    for mode in ("training", "evaluation"):
        folder = root / mode
        if mode == "evaluation" and not (folder / "pregame_quotes.csv").exists():
            print("evaluation: skipped (Kalshi data not collected yet)")
            continue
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
                if mode == "evaluation":
                    ticker = game["ticker"]
                    path = folder / "raw" / f"{pk}_{ticker}_candles.json"
                    candles = home_candles(json.loads(path.read_bytes())["candlesticks"], ticker, feed)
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

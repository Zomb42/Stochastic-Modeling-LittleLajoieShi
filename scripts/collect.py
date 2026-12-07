"""Collect public MLB catalogs, play feeds, and Kalshi price samples.

Python standard library only; all network operations are public GET requests.
Responses are cached. Use a new --out directory to take a fresh snapshot.

From the repository root:
  Pilot snapshot (catalogs, matches, price samples) into data/ by default.
    python -m scripts.collect --out data_local
  Select both games.csv files with python -m scripts.select_games --help.
  Training downloads MLB feeds for the IDs in training/games.csv.
    python -m scripts.collect --training --out <batch>
  Evaluation reads evaluation/games.csv and downloads MLB feeds and Kalshi prices.
    python -m scripts.collect --evaluations --out <batch>
"""

import argparse
from pathlib import Path

from src.mlb_kalshi.collect import collect_batch, collect_pilot


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", type=Path, default=Path(__file__).resolve().parents[1] / "data")
    parser.add_argument("--seed-cache", type=Path, help="Optional directory of previously fetched responses")
    parser.add_argument("mode", nargs="?", choices=["pilot", "training", "evaluation"])
    parser.add_argument("--games", type=Path, help="Optional input manifest for a new batch")
    parser.add_argument("--allow-overlap", action="store_true",
                        help="Permit games in both lists; evaluation reuses training feeds via hard links")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--training", dest="batch_mode", action="store_const", const="training")
    modes.add_argument("--evaluations", dest="batch_mode", action="store_const", const="evaluation")
    args = parser.parse_args()
    if args.mode and args.batch_mode:
        parser.error("Specify a positional mode or a mode flag, not both")
    args.mode = args.batch_mode or args.mode or "pilot"
    if args.mode != "pilot":
        return collect_batch(args)
    return collect_pilot(args)


if __name__ == "__main__":
    main()

"""Select reproducible, disjoint MLB training and market-linked evaluation lists."""

import argparse
import json
import random
from collections import defaultdict
from datetime import date
from pathlib import Path
from urllib.parse import urlencode

from src.mlb_kalshi.collect import DATA, batch_json
from src.mlb_kalshi.kalshi import write_csv


def eligible(game, start, end):
    return (game["gameType"] == "R" and game["status"]["abstractGameState"] == "Final"
            and start <= game["officialDate"] <= end)


def training_pool(start, end, out):
    games = {}
    for year in range(int(start[:4]), int(end[:4]) + 1):
        first, last = max(start, f"{year}-01-01"), min(end, f"{year}-12-31")
        annual = DATA / "catalog/raw" / f"mlb_schedule_{year}.json"
        cached = DATA / "training/raw" / f"schedule_{first}_{last}.json"
        if cached.exists():
            schedule = json.loads(cached.read_bytes())
        elif annual.exists() and last <= json.loads((DATA / "summary.json").read_bytes())["checked_at_utc"][:10]:
            schedule = json.loads(annual.read_bytes())
        else:
            params = urlencode(dict(sportId=1, startDate=first, endDate=last, gameTypes="R"))
            schedule = batch_json(out / "training/raw" / f"schedule_{first}_{last}.json",
                                  "https://statsapi.mlb.com/api/v1/schedule?" + params)
        for day in schedule["dates"]:
            for game in day["games"]:
                if eligible(game, first, last):
                    games[game["gamePk"]] = {"gamePk": game["gamePk"], "date": game["officialDate"]}
    return games


def evaluation_pool(start, end):
    catalog = DATA / "catalog"
    matches = json.loads((catalog / "mlb_outcome_checked_matches.json").read_bytes())
    contracts = defaultdict(set)
    for tier in ("historical", "live"):
        for market in json.loads((catalog / "raw" / f"KXMLBGAME_{tier}.json").read_bytes()):
            if market["result"] in ("yes", "no"):
                contracts[market["event_ticker"]].add(market["ticker"])
    games = {}
    for match in sorted(matches["matched"], key=lambda row: row["event_ticker"]):
        game = match["game"]
        tickers = contracts.get(match["event_ticker"])
        if tickers and eligible(game, start, end):
            games.setdefault(game["gamePk"], {"gamePk": game["gamePk"], "ticker": min(tickers)})
    return games


def select(args):
    out = args.out
    paths = [out / mode / "games.csv" for mode in ("training", "evaluation")]
    if any(p.exists() for p in paths):
        raise ValueError("A games.csv already exists; choose a new --out batch root")
    train = training_pool(args.train_start, args.train_end, out)
    evaluation = evaluation_pool(args.eval_start, args.eval_end)
    # The pilot games have already been used for development.
    for g in json.loads((DATA / "summary.json").read_bytes())["mlb_price_samples"]:
        evaluation.pop(g["gamePk"], None)
    rng = random.Random(args.seed)
    if (len(train) < args.train_limit or len(evaluation) < args.eval_limit
            or len(train.keys() | evaluation.keys()) < args.train_limit + args.eval_limit):
        raise ValueError(f"Insufficient distinct eligible games: training={len(train)}, "
                         f"evaluation={len(evaluation)}, shared={len(train.keys() & evaluation.keys())}")
    candidates = sorted(evaluation)
    rng.shuffle(candidates)
    selected = []
    spare = len(train) - args.train_limit
    for pk in candidates:
        if pk in train:
            if spare == 0:
                continue
            spare -= 1
        selected.append(pk)
        if len(selected) == args.eval_limit:
            break
    train_ids = rng.sample(sorted(train.keys() - set(selected)), args.train_limit)
    for path, pool, ids in zip(paths, [train, evaluation], [train_ids, selected]):
        path.parent.mkdir(parents=True, exist_ok=True)
        rows = [pool[i] for i in sorted(ids)]
        write_csv(path, rows, list(rows[0]))
        print(f"Selected {len(rows)} games for {path} (seed {args.seed})")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for prefix in ("train", "eval"):
        for bound in ("start", "end"):
            parser.add_argument(f"--{prefix}-{bound}", required=True,
                                type=lambda s: date.fromisoformat(s).isoformat())
        aliases = ["--training"] if prefix == "train" else ["--evalutations", "--evaluations"]
        parser.add_argument(*aliases, f"--{prefix}-limit", dest=f"{prefix}_limit", type=int, required=True)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--out", type=Path, default=DATA)
    args = parser.parse_args()
    if args.train_start > args.train_end or args.eval_start > args.eval_end or min(args.train_limit, args.eval_limit) < 1:
        parser.error("Use ordered date ranges and positive limits")
    try:
        select(args)
    except ValueError as err:
        parser.error(str(err))

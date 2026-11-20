"""Build first-pitch-to-next-first-pitch transitions from final MLB feeds."""

import argparse
import csv
import json
from pathlib import Path

from src.mlb_kalshi.game_state import reconstruct


def build(folder, manifest=None):
    with (manifest or folder / "games.csv").open(newline="", encoding="utf-8") as source:
        games = list(csv.DictReader(source))
    output = folder / "transitions.csv"
    pending = output.with_suffix(".part")
    count = 0
    with pending.open("w", newline="", encoding="utf-8") as dest:
        writer = None
        for game in games:
            pk = int(game["gamePk"])
            feed = json.loads((folder / "raw" / f"{pk}_feed.json").read_bytes())
            pas, _, _, _ = reconstruct(feed)
            for i, pa in enumerate(pas):
                if pa["anchor_ts"] is None:
                    raise ValueError(f"{pk} PA {pa['pa_index']} lacks first pitch")
                nxt = pas[i+1] if i+1 < len(pas) else None
                if nxt and nxt["anchor_ts"] is None:
                    raise ValueError(f"{pk} PA {nxt['pa_index']} lacks first pitch")
                before = pa["before_home_score"], pa["before_away_score"]
                after = ((nxt["before_home_score"], nxt["before_away_score"]) if nxt else
                         (pa["after_home_score"], pa["after_away_score"]))
                if not nxt and after[0] == after[1]:
                    raise ValueError(f"{pk} has no final winner")
                row = dict(gamePk=pk, pa_index=pa["pa_index"], inning=pa["inning"], half=pa["half"],
                           outs=pa["before_outs"], bases=pa["before_bases"], score_diff=before[0]-before[1],
                           next_inning=nxt["inning"] if nxt else None, next_half=nxt["half"] if nxt else None,
                           next_outs=nxt["before_outs"] if nxt else None, next_bases=nxt["before_bases"] if nxt else None,
                           next_score_diff=after[0]-after[1], runs=sum(after)-sum(before),
                           terminal="" if nxt else ("home_win" if after[0]>after[1] else "away_win"))
                if writer is None:
                    writer = csv.DictWriter(dest, fieldnames=row)
                    writer.writeheader()
                writer.writerow(row)
                count += 1
    pending.replace(output)
    print(f"Wrote {count} transitions from {len(games)} games to {output}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inputs", type=Path, default=Path("data/training"))
    parser.add_argument("--games", type=Path, help="Optional manifest of validated games")
    args = parser.parse_args()
    build(args.inputs, args.games)

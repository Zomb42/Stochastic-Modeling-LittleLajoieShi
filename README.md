# MLB In-Game Win Probability vs. Kalshi

Little, Lajoie, and Shi are developing an absorbing Markov-chain model to compare MLB win probabilities with historical Kalshi prices. The planned model uses pregame odds to set a team-strength factor (θ) that adjusts plate-appearance transition probabilities in favor of the pregame favorite. We will compare the resulting win probabilities with time-aligned Kalshi bid-ask midpoints during the game.

The six-game pilot validates the game states and market timing. Model fitting and evaluation on held-out games are the next research steps.

[Project direction](docs/project_direction.md) · [Data access](docs/data_access.md) · [Sport selection](docs/sport_selection.md) · [Pilot audit](results/pilot_alignment/ALIGNMENT_AUDIT.md) · [Team Drive](https://drive.google.com/drive/u/0/folders/1qFKVdHoFIpQGWxynndH0BruPZODYs43z)

## Reproduce the pilot

Run these commands from the repository root with Python 3.11 or newer. The tests and audit use the included snapshot and the Python standard library.

```sh
python -m unittest discover -s tests -v
python -m scripts.audit_alignment --out results/local
```

To generate timeline images as well, install the plotting dependency and pass `--plots`.

```sh
python -m pip install -r requirements.txt
python -m scripts.audit_alignment --out results/local --plots
```

The reference audit reconstructed 441 plate appearances in six games with zero score, out, or base-occupancy mismatches. It retained 241 comparisons under the initial timing and spread rules, 124 with a 30-second safety lag, and 120 with a 60-second lag.

## Repository layout

| Location | Contents |
| --- | --- |
| `src/mlb_kalshi/` | MLB collector, Kalshi helpers, game-state reconstruction, and quote alignment |
| `scripts/audit_alignment.py` | Offline audit, report, and timeline generation |
| `tests/` | Runner movement and quote timing regression tests |
| `data/catalog/` | Market catalogs, schedules, team metadata, and game matching results |
| `data/pilot/` | Six-game feeds, price histories, and derived sample tables |
| `data/summary.json`, `data/request_log.json` | Snapshot summary and original request provenance |
| `results/pilot_alignment/` | Reference audit report, tables, and timelines |
| `docs/` | Research scope, data access, and sport selection |

## Collect a new snapshot

Public MLB and Kalshi requests require no credentials. Choose a new output directory for fresh requests because the collector reuses cached responses. Pass the snapshot root to the audit.

```sh
python -m src.mlb_kalshi.collect --out data_local
python -m scripts.audit_alignment --inputs data_local --out results/local
```

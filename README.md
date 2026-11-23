# MLB In-Game Win Probability vs. Kalshi

Little, Lajoie, and Shi are developing an absorbing Markov-chain model to compare MLB win probabilities with historical Kalshi prices. A league-wide plate-appearance transition matrix is estimated for several training windows (2023, 2023–24, 2023–25, 2026, and 2023–26). For each game, a team-strength factor θ tilts those transitions so the model's first-pitch home win probability equals the last pregame Kalshi midpoint. We then compare the in-game model probabilities with time-aligned Kalshi bid-ask midpoints.

The MLB Stats API is the play-by-play source for both earlier training games and later market-linked evaluation games. Both use the same game-state reconstruction code.

The six-game pilot validates the game states and market timing. The model is in `src/mlb_kalshi/model.py`; the modeling choices are explained in [project direction](docs/project_direction.md#model-as-implemented).

[Project direction](docs/project_direction.md) · [Data access](docs/data_access.md) · [Sport selection](docs/sport_selection.md) · [Pilot audit](results/pilot_alignment/ALIGNMENT_AUDIT.md) · [Team Drive](https://drive.google.com/drive/u/0/folders/1qFKVdHoFIpQGWxynndH0BruPZODYs43z)

## Reproduce the pilot

Run these commands from the repository root with Python 3.11 or newer. The tests and audit use the included snapshot and the Python standard library.

```
python -m unittest discover -s tests -v
python -m scripts.audit_alignment --out results/local
```

To generate timeline images as well, install the plotting dependency and pass `--plots`.

```
python -m pip install -r requirements.txt
python -m scripts.audit_alignment --out results/local --plots
```

The reference audit reconstructed 441 plate appearances in six games with zero score, out, or base-occupancy mismatches. It retained 241 comparisons under the initial timing and spread rules, 124 with a 30-second safety lag, and 120 with a 60-second lag.

## Repository layout

| Location | Contents |
| --- | --- |
| `src/mlb_kalshi/` | MLB collector, Kalshi helpers, game-state reconstruction, and quote alignment |
| `scripts/select_games.py` | Selects disjoint training and evaluation samples and writes their game lists |
| `scripts/check_usability.py` | Checks each selected game and writes the usability report and lists of usable games |
| `scripts/build_transitions.py` | Builds the training transition table from cached MLB feeds |
| `src/mlb_kalshi/model.py` | Transition matrix, θ tilt, and win-probability solver (needs numpy) |
| `scripts/fit_baselines.py` | Run expectancy by season and training window |
| `scripts/evaluate.py` | Scores model and Kalshi forecasts on aligned plate appearances |
| `scripts/audit_alignment.py` | Offline audit, report, and timeline generation |
| `tests/` | Runner movement and quote timing regression tests |
| `data/catalog/` | Market catalogs, schedules, team metadata, and game matching results |
| `data/pilot/` | Six-game feeds, price histories, and derived sample tables |
| `data/training/` | Shared training sample with its game list, raw MLB feeds, and transition table |
| `data/evaluation/` | Shared evaluation sample with its game list, raw MLB feeds and Kalshi prices, and pregame quote table |
| `data/summary.json`, `data/request_log.json` | Snapshot summary and original request provenance |
| `results/pilot_alignment/` | Reference audit report, tables, and timelines |
| `data_local/<batch>/` | Local batch outputs, including training and evaluation folders, each split’s usable game list, and the batch-wide `usability.csv` |
| `results/local/` | Output from a local pilot audit run |
| `docs/` | Research scope, data access, and sport selection |

## Collect a new snapshot

Public MLB and Kalshi requests require no credentials. Choose a new output directory for fresh requests because the collector reuses cached responses. Pass the snapshot root to the audit.

```
python -m src.mlb_kalshi.collect --out data_local
python -m scripts.audit_alignment --inputs data_local --out results/local
```

## Training and evaluation batches

Run these commands from the repository root in PowerShell. Use a new batch folder. The project batches are `data_local/train2023_2024` (training only) and `data_local/seasons2025_2026`, made as follows. `all` takes every eligible game, and `--allow-overlap` lets the same games appear in both lists. Overlap is acceptable for the league-wide transition matrix; see [project direction](docs/project_direction.md#training-windows-and-overlap). Evaluation then hard-links the training feeds instead of downloading them again.

```
$batch = "data_local/seasons2025_2026"
python -m scripts.select_games --train-start 2025-01-01 --train-end 2026-12-31 --training all --eval-start 2025-01-01 --eval-end 2026-12-31 --evaluations all --allow-overlap --out $batch
python -m src.mlb_kalshi.collect --training --out $batch --allow-overlap
python -m src.mlb_kalshi.collect --evaluations --out $batch --allow-overlap
python -m scripts.check_usability --inputs $batch
python -m scripts.build_transitions --inputs "$batch/training" --games "$batch/training/usable_games.csv"
python -m scripts.fit_baselines --transitions data_local/train2023_2024/training/transitions.csv "$batch/training/transitions.csv"
python -m scripts.evaluate --transitions data_local/train2023_2024/training/transitions.csv "$batch/training/transitions.csv" --eval-batch $batch
```

Without `--allow-overlap`, selection takes a numbered sample and keeps the two lists disjoint.

To inspect excluded games and the reasons they failed:

```
Import-Csv "$batch/usability.csv" | Where-Object usable -eq 'False' | Format-Table mode, gamePk, reason -AutoSize
```

Both windows are inclusive. Training draws from completed regular-season MLB schedule games. Evaluation draws from distinct completed regular-season games in the saved outcome-checked catalog with an actual binary Kalshi contract. Pilot games are excluded from evaluation. Selection uses the seed and samples without replacement before checking price coverage. Choose an unused batch root to preserve existing manifests.

Each collector reads its own `games.csv` under the batch root. Omit `--out` to replay the included lists under `data/`. The transition builder reconstructs each feed, checks scores, outs and occupied bases, and writes one row per plate appearance (with its season) from the state at the start of that plate appearance to the start of the next one, or to the end of the game. Plate appearances with no pitch, such as automatic intentional walks, are kept. The extra-inning automatic runner comes from the feed's `runner_placed` event. The included two-game training batch is a collection check.

Evaluation accepts a CSV with `gamePk,ticker` from the outcome-checked catalog. It saves the MLB feed and raw Kalshi minute candles under `data/evaluation/raw/` and looks back 24 hours before the first pitch. In `pregame_quotes.csv`, the midpoint represents the home side of the last strictly earlier two-sided quote. Age and spread are retained for filtering. A missing pregame quote leaves those fields blank. The six-game reference audit still reads `data/pilot/`.

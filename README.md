# MLB In-Game Win Probability vs. Kalshi

Little, Lajoie, and Shi are developing an absorbing Markov-chain model to compare MLB win probabilities with historical Kalshi prices. The planned model uses pregame odds to set a team-strength factor (θ) that adjusts plate-appearance transition probabilities in favor of the pregame favorite. We will compare the resulting win probabilities with time-aligned Kalshi bid-ask midpoints during the game.

The MLB Stats API is the play-by-play source for both earlier training games and later market-linked evaluation games. Both use the same game-state reconstruction code.

The six-game pilot validates the game states and market timing. Model fitting and evaluation on held-out games are the next research steps.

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

Run these commands from the repository root in PowerShell. Use a new batch folder. This example selects 50 training games and 20 evaluation games from the full 2025 regular season.

```
$batch = "data_local/season2025_fresh"
python -m scripts.select_games --train-start 2025-01-01 --train-end 2025-12-31 --training 50 --eval-start 2025-01-01 --eval-end 2025-12-31 --evalutations 20 --seed 42 --out $batch
python -m src.mlb_kalshi.collect --training --out $batch
python -m src.mlb_kalshi.collect --evalutations --out $batch
python -m scripts.check_usability --inputs $batch
python -m scripts.build_transitions --inputs "$batch/training" --games "$batch/training/usable_games.csv"
```

To inspect excluded games and the reasons they failed:

```
Import-Csv "$batch/usability.csv" | Where-Object usable -eq 'False' | Format-Table mode, gamePk, reason -AutoSize
```

Both windows are inclusive. Training draws from completed regular-season MLB schedule games. Evaluation draws from distinct completed regular-season games in the saved outcome-checked catalog with an actual binary Kalshi contract. Pilot games are excluded from evaluation. Selection uses the seed and samples without replacement before checking price coverage. The lists stay disjoint even for overlapping windows. For a forward-in-time evaluation, end the training window before the evaluation window begins. Choose an unused batch root to preserve existing manifests.

Each collector reads its own `games.csv` under the batch root. Omit `--out` to replay the included lists under `data/`. The transition builder reconstructs each feed, checks scores, outs and occupied bases, and writes one row per plate appearance from its first pitch to the next first pitch or terminal outcome. An appearance without a first-pitch anchor requires review. The included two-game training batch is a collection check.

Evaluation accepts a CSV with `gamePk,ticker` from the outcome-checked catalog. It saves the MLB feed and raw Kalshi minute candles under `data/evaluation/raw/` and looks back 24 hours before the first pitch. In `pregame_quotes.csv`, the midpoint represents the home side of the last strictly earlier two-sided quote. Age and spread are retained for filtering. A missing pregame quote leaves those fields blank. The six-game reference audit still reads `data/pilot/`.

# MLB In-Game Win Probability vs. Kalshi

Little, Lajoie, and Shi: an absorbing Markov-chain model of MLB games, compared with historical Kalshi prices.

- **Transition matrix.** A league-wide 24-state plate-appearance transition matrix is estimated from 2023–26 MLB play-by-play.
- **Win probability.** P(home win) is calculated for every game state.
- **Pregame strength.** A per-game factor θ tilts the transitions so the model starts at Kalshi's pregame price.
- **Comparison.** The model is compared with Kalshi bid-ask midpoints at 196,625 plate appearances in 4,291 games from 2025–26.

**Findings** (details in [docs/model_and_results.md](docs/model_and_results.md)):

- **Accuracy.** With θ, the chain is statistically tied with Kalshi: Brier score 0.1576 vs 0.1573, gap +0.0003 with a 95% interval of −0.0001 to +0.0007. Without θ, it is clearly worse (+0.0019).
- **Price tracking.** The model's price tracks the market. The mean gap is 1.6¢, and changes between plate appearances correlate at 0.97.
- **Training window.** It doesn't matter: 2023, 2023–24, 2023–25, 2026, and 2023–26 give the same results.
- **Calibration.** Both forecasts are well calibrated. Both slightly overstate the home team in the 10–40% and 60–70% ranges, the model by about 2 points.

[Model and results](docs/model_and_results.md) · [Evaluation tables](results/evaluation/EVALUATION.md) · [Baseline tables](results/baselines/BASELINES.md) · [Data access](docs/data_access.md) · [Pilot alignment audit](results/pilot_alignment/ALIGNMENT_AUDIT.md) · [Team Drive](https://drive.google.com/drive/u/0/folders/1qFKVdHoFIpQGWxynndH0BruPZODYs43z)

## Setup

Use Python 3.11 or newer.

```
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
```

The tests need no downloaded data.

## Reproduce the results

The full data set is about 9 GB and lives in `data_local/`, which git ignores. Collection uses public endpoints and needs no credentials. Expect roughly 40 minutes per 4,860 MLB feeds and 15 minutes for the Kalshi prices. Commands are written for PowerShell; in bash, replace `$batch = ...` with `batch=...` and use `$batch` the same way.

```
# 2023–24: training only
$batch = "data_local/train2023_2024"
python -m scripts.select_games --train-start 2023-01-01 --train-end 2024-12-31 --training all --eval-start 2025-01-01 --eval-end 2026-12-31 --evaluations all --allow-overlap --out $batch
python -m src.mlb_kalshi.collect --training --out $batch
python -m scripts.check_usability --inputs $batch
python -m scripts.build_transitions --inputs "$batch/training" --games "$batch/training/usable_games.csv"

# 2025–26: training and Kalshi evaluation, sharing the same games
$batch = "data_local/seasons2025_2026"
python -m scripts.select_games --train-start 2025-01-01 --train-end 2026-12-31 --training all --eval-start 2025-01-01 --eval-end 2026-12-31 --evaluations all --allow-overlap --out $batch
python -m src.mlb_kalshi.collect --training --out $batch --allow-overlap
python -m src.mlb_kalshi.collect --evaluations --out $batch --allow-overlap
python -m scripts.check_usability --inputs $batch
python -m scripts.build_transitions --inputs "$batch/training" --games "$batch/training/usable_games.csv"

# Results (about 2 minutes)
python -m scripts.fit_baselines --transitions data_local/train2023_2024/training/transitions.csv data_local/seasons2025_2026/training/transitions.csv
python -m scripts.evaluate --transitions data_local/train2023_2024/training/transitions.csv data_local/seasons2025_2026/training/transitions.csv --eval-batch data_local/seasons2025_2026
```

**Notes on the commands:**
- **Training and evaluation overlap.** `--allow-overlap` lets the training and evaluation lists share games, which is appropriate for a league-wide matrix (see [the reasoning](docs/model_and_results.md#evaluation-design)). The evaluation collector hard-links the training feeds instead of downloading them again.
- **Evaluation list for 2023–24.** The 2023–24 batch also writes an evaluation list, but it is never collected.
- **Excluded games.** `usability.csv` in each batch lists excluded games and the reason for each.
- **Caching.** Collectors cache every response, so an interrupted run can simply be restarted.
- **Disjoint lists.** Without `--allow-overlap`, `select_games` takes numbered random samples (with `--seed`) and keeps the two lists disjoint.

The original six-game alignment audit runs offline from the included snapshot in `data/`:

```
python -m scripts.audit_alignment --out results/local [--plots]
```

## Repository layout

| Location | Contents |
| --- | --- |
| `src/mlb_kalshi/game_state.py` | Rebuilds outs, runners, and score at every plate appearance from an MLB feed and checks them against MLB |
| `src/mlb_kalshi/model.py` | Transition matrix, θ tilt, and win-probability calculation |
| `src/mlb_kalshi/alignment.py` | Matches each plate appearance to the last valid Kalshi quote before it |
| `src/mlb_kalshi/collect.py`, `kalshi.py` | MLB and Kalshi downloads (cached) and candle helpers |
| `scripts/select_games.py` | Writes the training and evaluation game lists for a batch |
| `scripts/check_usability.py` | Flags games that fail reconstruction or lack qualifying quotes |
| `scripts/build_transitions.py` | Writes one row per plate appearance (state before, state after, runs, season) |
| `scripts/fit_baselines.py` | Run expectancy by season and window, plus matrix exports, written to `results/baselines/` |
| `scripts/evaluate.py` | Brier score, log loss, calibration, and price movement against Kalshi, written to `results/evaluation/` |
| `scripts/audit_alignment.py` | Six-game pilot audit and timelines |
| `tests/` | Game-state reconstruction, quote timing, and model tests |
| `data/` | Small included snapshot: market catalogs, schedules, team matching, and pilot games |
| `results/` | Generated reports. `results/evaluation/observations.csv` (28 MB) is not committed; rerun `evaluate` to create it |
| `docs/archive/` | Proposal-era scope and sport-selection notes |

# MLB In-Game Win Probability vs. Kalshi

Little, Lajoie, and Shi: an absorbing Markov-chain model of MLB games, compared with historical Kalshi prices.

- **Transition matrix.** A league-wide 24-state plate-appearance transition matrix is estimated from 2023–26 MLB play-by-play.
- **Win probability.** P(home win) is calculated for every game state.
- **Pregame strength.** A per-game factor θ tilts the transitions so the model starts at Kalshi's pregame price.
- **Comparison.** The model is compared with Kalshi bid-ask midpoints at 196,625 plate appearances in 4,291 games from 2025–26.

**Findings** (details in [docs/report.md](docs/report.md)):

- **Accuracy.** With θ, the chain is statistically tied with Kalshi: Brier score 0.1576 vs 0.1573, gap +0.0003 with a 95% interval of −0.0001 to +0.0007. Without θ, it is clearly worse (+0.0019).
- **Price tracking.** The model's price tracks the market. The mean gap is 1.6¢, and changes between plate appearances correlate at 0.97.
- **Training window.** It doesn't matter: 2023, 2023–24, 2023–25, 2026, and 2023–26 give the same results.
- **Calibration.** Both forecasts are well calibrated. Both slightly overstate the home team in the 10–40% and 60–70% ranges, the model by about 2 points.
- **Timing.** One forecast per plate appearance, at its first pitch: a median of 3.1 minutes apart within a game. Nothing is averaged before scoring.
- **Held-out validation.** Fitted on 2023–24 only, the chain matches 2025–26 half-innings closely (a runner reaches third base in 21.8% of half-innings in both). It underestimates big innings and blowouts and produces too many one-run games and extra innings.
- **Situational matrices and fading θ.** Nine matrices (inning group × behind/tied/ahead) show a real late-game effect and fix most of the simulated one-run-game and blowout misses, but improve forecasts by only 0.0001 (not significant). A θ that fades during the game does not help ([section 9](docs/report.md#9-situational-matrices-and-a-fading-θ)).
- **When the model and Kalshi disagree.** About a fifth of a typical disagreement comes true (½ is needed to beat the market). The model has the edge in extra innings and tied games, but not significantly. It overstates late comebacks by the trailing team. Mock trading only the situations where it wins (chosen on the other season) gains under 1¢ per contract at the midpoint before fees, not distinguishable from zero ([section 10](docs/report.md#10-when-the-model-and-kalshi-disagree)).
- **Teams.** We underestimate Milwaukee, the best team in 2025 and 2026, by about 9 points at first pitch. The miss is inherited from Kalshi's pregame price; the chain adds only 0.2¢ during games. Average (Texas) and bad (Colorado) teams are priced within luck ([section 11](docs/report.md#11-team-case-study-milwaukee-texas-colorado)).

[Model and results](docs/report.md) · [Terms used](docs/report.md#1-terms-used-in-this-report) · [Evaluation tables](results/evaluation/EVALUATION.md) · [Simulation and validation](results/simulation/SIMULATION.md) · [Disagreements and teams](results/disagreement/DISAGREEMENT.md) · [Baseline tables](results/baselines/BASELINES.md) · [Documentation of changes](docs/changelog.md) · [Data access](docs/data_access.md) · [Pilot alignment audit](results/pilot_alignment/ALIGNMENT_AUDIT.md) · [Team Drive](https://drive.google.com/drive/u/0/folders/1qFKVdHoFIpQGWxynndH0BruPZODYs43z)

## Setup

Use Python 3.11 or newer.

```
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
```

The tests need no downloaded data.

## Reproduce the results

The full data set is about 9 GB and lives in `data_local/`, which git ignores. Collection uses public endpoints and needs no credentials. Expect roughly 40 minutes per 4,860 MLB feeds and 15 minutes for the Kalshi prices. Commands are given for PowerShell, then for bash.

**Pipeline order:** `select_games` → `collect` → `check_usability` → `build_transitions` → `fit_baselines` (and `season_stability`) → `evaluate` → `simulate` → `situational`. `disagreement` and `mock_trade` analyse the committed evaluation output; `game_timeline` and `audit_alignment` are diagnostics.

```powershell
# 2023–24: training only
$batch = "data_local/train2023_2024"
python -m scripts.select_games --train-start 2023-01-01 --train-end 2024-12-31 --training all --eval-start 2025-01-01 --eval-end 2026-12-31 --evaluations all --allow-overlap --out $batch
python -m scripts.collect --training --out $batch
python -m scripts.check_usability --inputs $batch
python -m scripts.build_transitions --inputs "$batch/training" --games "$batch/training/usable_games.csv"

# 2025–26: training and Kalshi evaluation, sharing the same games
$batch = "data_local/seasons2025_2026"
python -m scripts.select_games --train-start 2025-01-01 --train-end 2026-12-31 --training all --eval-start 2025-01-01 --eval-end 2026-12-31 --evaluations all --allow-overlap --out $batch
python -m scripts.collect --training --out $batch --allow-overlap
python -m scripts.collect --evaluations --out $batch --allow-overlap
python -m scripts.check_usability --inputs $batch
python -m scripts.build_transitions --inputs "$batch/training" --games "$batch/training/usable_games.csv"

# Results (evaluate fits θ for every game under five training windows: about 1¾ hours on a laptop; simulate about 12 minutes)
python -m scripts.fit_baselines --transitions data_local/train2023_2024/training/transitions.csv data_local/seasons2025_2026/training/transitions.csv
python -m scripts.evaluate --transitions data_local/train2023_2024/training/transitions.csv data_local/seasons2025_2026/training/transitions.csv --eval-batch data_local/seasons2025_2026

# Simulation and held-out validation: train 2023–24, validate on 2025–26
python -m scripts.simulate --train data_local/train2023_2024/training/transitions.csv --validate data_local/seasons2025_2026/training/transitions.csv --eval-batch data_local/seasons2025_2026

# Situational matrices and fading θ (a few minutes on 8 cores; reuses results/evaluation/predictions_by_pa.csv.gz)
python -m scripts.situational --transitions data_local/train2023_2024/training/transitions.csv data_local/seasons2025_2026/training/transitions.csv
```

In bash, the collection steps are:

```bash
# 2023–24: training only
batch="data_local/train2023_2024"
python -m scripts.select_games --train-start 2023-01-01 --train-end 2024-12-31 --training all --eval-start 2025-01-01 --eval-end 2026-12-31 --evaluations all --allow-overlap --out "$batch"
python -m scripts.collect --training --out "$batch"
python -m scripts.check_usability --inputs "$batch"
python -m scripts.build_transitions --inputs "$batch/training" --games "$batch/training/usable_games.csv"

# 2025–26: training and Kalshi evaluation, sharing the same games
batch="data_local/seasons2025_2026"
python -m scripts.select_games --train-start 2025-01-01 --train-end 2026-12-31 --training all --eval-start 2025-01-01 --eval-end 2026-12-31 --evaluations all --allow-overlap --out "$batch"
python -m scripts.collect --training --out "$batch" --allow-overlap
python -m scripts.collect --evaluations --out "$batch" --allow-overlap
python -m scripts.check_usability --inputs "$batch"
python -m scripts.build_transitions --inputs "$batch/training" --games "$batch/training/usable_games.csv"
```

The results and simulation commands use no variables and are the same in both shells.

**Notes on the commands:**
- **Training and evaluation overlap.** `--allow-overlap` lets the training and evaluation lists share games, which is appropriate for a league-wide matrix (see [the reasoning](docs/report.md#65-training-and-evaluation-design)). The evaluation collector hard-links the training feeds instead of downloading them again.
- **Evaluation list for 2023–24.** The 2023–24 batch also writes an evaluation list, but it is never collected.
- **Excluded games.** `usability.csv` in each batch lists excluded games and the reason for each.
- **Caching.** Collectors cache every response, so an interrupted run can simply be restarted.
- **Disjoint lists.** Without `--allow-overlap`, `select_games` takes numbered random samples (with `--seed`) and keeps the two lists disjoint.

These run offline from the committed files: the original six-game alignment audit, the plate-by-plate timeline of the snapshot evaluation game, part A of the simulation (exact recursion vs simulated games), and the disagreement and team analysis.

```
python -m scripts.audit_alignment --out results/local [--plots]
python -m scripts.game_timeline --batch data/sample_batch --game 777486
python -m scripts.simulate --out results/local/simulation
python -m scripts.disagreement          # sections 10–11: disagreements with Kalshi and the team case study (seconds)
python -m scripts.mock_trade            # section 10.5: mock trades of the model's disagreements (midpoint, no fees)
```

## Repository layout

| Location | Contents |
| --- | --- |
| `src/mlb_kalshi/game_state.py` | Rebuilds outs, runners, and score at every plate appearance from an MLB feed and checks them against MLB |
| `src/mlb_kalshi/model.py` | Transition matrix, θ tilt, and win-probability calculation |
| `src/mlb_kalshi/situational.py` | Extension of `model.py`: a matrix per inning group × score situation, and a θ that fades by inning |
| `src/mlb_kalshi/metrics.py` | MSPE (Brier), game-weighted MSPE, distance from Kalshi, share of the disagreement that came true, and game-bootstrap intervals, with the formulas in the docstring |
| `src/mlb_kalshi/simulate.py` | Monte Carlo simulation of half-innings and whole games from the transition matrix |
| `src/mlb_kalshi/path_stats.py` | Exact absorbing-chain path statistics (fundamental matrix, hitting probabilities) and the same statistics from observed games |
| `src/mlb_kalshi/alignment.py` | Matches each plate appearance to the last valid Kalshi quote before it |
| `src/mlb_kalshi/collect.py`, `kalshi.py` | MLB and Kalshi download functions (cached) and candle helpers |
| `scripts/collect.py` | Command line for collection: pilot snapshot, or a batch's training feeds and evaluation prices |
| `scripts/select_games.py` | Writes the training and evaluation game lists for a batch |
| `scripts/check_usability.py` | Flags games that fail reconstruction or lack qualifying quotes |
| `scripts/build_transitions.py` | Writes one row per plate appearance (state before, state after, runs, season) |
| `scripts/fit_baselines.py` | Run expectancy by season and window, plus matrix exports, written to `results/baselines/` |
| `scripts/season_stability.py` | Tests whether the transition matrix differs by season (G-test per state, run expectancy by season), written to `results/baselines/SEASON_STABILITY.md` |
| `scripts/evaluate.py` | MSPE, log loss, calibration, timing, and price movement against Kalshi, written to `results/evaluation/` |
| `scripts/simulate.py` | Recursion check by simulation, and held-out validation of path statistics, written to `results/simulation/` |
| `scripts/situational.py` | Situational matrices and fading θ: are the matrices different, do they forecast better, do they fix the simulation misses; written to `results/situational/` |
| `scripts/disagreement.py` | Where the model and Kalshi disagree (Brier by half-inning, share of the disagreement that came true by situation, an illustrative trading table) and the team case study, written to `results/disagreement/` |
| `scripts/mock_trade.py` | Mock trades at Kalshi's midpoint (no fees): where on the game and price curve the model wins, those cells traded out of sample, and team-based trades, written to `results/disagreement/MOCK_TRADES.md` |
| `scripts/game_timeline.py` | One game plate appearance by plate appearance: chain vs Kalshi, written to `results/timelines/` |
| `scripts/audit_alignment.py` | Six-game pilot audit and timelines |
| `tests/` | Game-state reconstruction, quote timing, model, simulation, and metric tests |
| `data/catalog/` | Kalshi market catalogs, MLB schedules and teams, and game-to-market matching tables |
| `data/pilot/` | Six pilot games (candles, plays, raw responses) with `summary.json` and `request_log.json`, used by `audit_alignment` |
| `data/sample_batch/` | A tiny example batch (`training/`, `evaluation/`) showing the batch layout; `game_timeline` uses its game 777486 |
| `data_local/` | Full collected batches (about 9 GB); ignored by git |
| `results/` | Generated reports. `results/evaluation/predictions_by_pa.csv.gz` holds every scored plate appearance with Kalshi's price and the model's forecasts. The full `observations.csv` (every training window) is not committed; rerun `evaluate` to create it. `results/local/` is scratch output for the offline commands and is ignored by git |
| `docs/report.md` | Model, methods, and results write-up |
| `docs/changelog.md` | Summary of changes made for the November review |
| `docs/data_access.md` | Data sources, endpoints, and sharing rules |
| `docs/archive/` | Proposal-era scope and sport-selection notes |

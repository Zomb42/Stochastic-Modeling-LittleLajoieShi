# Response to the November review

Branch `feedback`, December 1, 2026. Each comment from the review, what changed, and where to find it.

## Why the results were hard to find

The model, the Kalshi comparison, and the results tables were on the branch `derickInitial`, which had not been merged into `main`. `main` held only the data pipeline and the alignment audit. `derickInitial` has now been merged into `main` (a fast-forward: no conflicts, no new merge commit), and `feedback` is based on that `main`. The difference between `main` and `feedback` is exactly the work described below.

## Comment by comment

| Comment | What changed | Where |
|---|---|---|
| No explicit definition of the Markov process and the choice of state space | Formal definition: time index (plate appearances), the full state X_t = (inning, half, outs, runners, score difference), absorbing states, the 24-state half-inning kernel, the full transition table including end-of-game rules, the maximum-likelihood estimate, and the absorption equations. A section on why each state variable is in or out. | [Report §4](model_and_results.md#4-the-markov-process) |
| How θ is used, and exactly how pregame odds enter the model | The pregame price rule, the exponential-tilt formula with run values, a worked row of tilted probabilities, the properties that make θ well defined (monotone, unique solution), the fitting algorithm step by step, the scale of θ in runs per 9 innings, the distribution of fitted θ over 4,291 games, and alternatives considered. | [Report §5](model_and_results.md#5-pregame-odds-and-the-strength-parameter-θ) |
| Only results are in the email; no simulation results in the repository | Kalshi comparison tables are now on this branch. New Monte Carlo simulator plays games one plate appearance at a time; it confirms the exact win-probability calculation and produces the held-out validation. | [Report §7–8](model_and_results.md#7-results-markov-chain-vs-kalshi), [EVALUATION.md](../results/evaluation/EVALUATION.md), [SIMULATION.md](../results/simulation/SIMULATION.md), [simulate.py](../src/mlb_kalshi/simulate.py) |
| Are predictions updated by minute, by hour, or aggregated over the year? | One forecast per plate appearance, made at its first pitch, compared with the Kalshi quote from the last 1-minute candle before that pitch. Nothing is aggregated before scoring. A timing table (observations per game, clock time between them, quote age) and a plotted example game show this directly. | [Report §6.1](model_and_results.md#61-one-forecast-per-plate-appearance), [timeline plot](../results/timelines/2025-06-16_BOS_at_SEA_777486.png), [EVALUATION.md, Prediction timing](../results/evaluation/EVALUATION.md#prediction-timing) |
| Add an explicit expression for the mean squared prediction error, available in the repository | MSPE written out, plus a game-weighted version, the gap to Kalshi, the distance from Kalshi, the identity linking them, and the game-bootstrap interval. The same formulas are in the code's docstring and are unit-tested. Every scored plate appearance, with Kalshi's price and the model's forecast, is committed so anyone can recompute the numbers. | [Report §6.3](model_and_results.md#63-mean-squared-prediction-error), [metrics.py](../src/mlb_kalshi/metrics.py), [predictions_by_pa.csv.gz](../results/evaluation/predictions_by_pa.csv.gz), per-game MSPE in [games.csv](../results/evaluation/games.csv) |
| Two-level HMM with aggressive and conservative regimes | Formulated: hidden regimes, regime dynamics, regime-specific kernels, Baum–Welch estimation, forecasting through the forward filter, and how it will be tested. Not yet implemented. An observed late-and-close regime comes first as the simpler test. | [Report §9](model_and_results.md#9-planned-extension-two-regime-hidden-markov-model) |
| Check statistics such as how often a runner reaches third base against a validation set | Done. Matrix fitted on 2023–24 only; compared with 2025–26 games it never saw. Statistics: runs per half-inning and their distribution, plate appearances per half-inning, how often a runner reaches 3rd, plate appearances with a runner on 3rd, runner in scoring position, runner on 3rd with fewer than 2 outs, runs from each of the 24 states, runs by inning, and whole-game statistics (home win rate, extra innings, walk-offs, margins, runs per game). Each has an exact chain value, a simulated value, and the observed value with its standard error. | [Report §8](model_and_results.md#8-simulation-results-and-validation-on-held-out-games), [SIMULATION.md](../results/simulation/SIMULATION.md), [path_stats.py](../src/mlb_kalshi/path_stats.py) |
| Explain baseball and Kalshi jargon for the presentation and future readers | A three-part glossary opens the report: baseball terms, Kalshi and market-data terms, and modeling and statistics terms. | [Report §1](model_and_results.md#1-terms-used-in-this-report) |
| Schedule a meeting next week | Not a repository item; the team will send times. | |

## What the new work found

- **The Kalshi comparison holds up with strictly out-of-sample training.** Training only on seasons before each evaluation season, MSPE is 0.1576 for the chain and 0.1573 for Kalshi; the gap is +0.0003 (95% interval −0.0001 to +0.0007). Same result as before.
- **Forecast timing, measured.** Scored forecasts are a median of 3.1 minutes apart within a game (46 per game on average), and the Kalshi quote used is a median of 19 seconds old.
- **The simulation confirms the exact calculation.** In 10 game situations, 200,000 simulated games each, the largest difference from the exact win probability is 2.0 standard errors.
- **The professor's suggested check passes.** Fitted on 2023–24, the chain says a runner reaches third base in 21.8% of half-innings; in 82,571 held-out half-innings from 2025–26 it is 21.8%. Runs, plate appearances, and runner-in-scoring-position rates per half-inning also match.
- **The check also finds where the chain fails.** It underestimates runs after the first batters reach (bases loaded, 0 outs: 2.50 observed vs 2.27 expected), ignores lineup order across innings, misreads extra-inning strategy (runner reaches 3rd 70.5% vs 64.6%), and produces too many one-run games (30.0% vs 28.4%) and too few blowouts (25.7% vs 28.7% decided by 5 or more). These point to the situation-dependent kernel and the regime model as the next steps.

## Reproducibility check

Before producing the new results, the full data set was collected again from scratch with the commands in the [README](../README.md#reproduce-the-results) (about 9 GB, kept out of git in `data_local/`). It matches the earlier run exactly:

| Check | Earlier run | This run |
|---|---|---|
| 2023–24 plate appearances | 367,409 | 367,409 |
| 2025–26 plate appearances | 367,715 | 367,715 |
| Usable Kalshi games / scored plate appearances | 4,291 / 196,625 | 4,291 / 196,625 |
| `run_expectancy.csv`, `transition_matrix_2023-26.csv`, `transitions_with_runs_2023-26.csv`, `BASELINES.md` | committed | regenerated byte for byte |
| Fitted θ, 4,291 games × 5 training windows | committed in `games.csv` | identical in every cell |
| MSPE, log loss, and bootstrap intervals for every forecast | committed in `EVALUATION.md` | identical to 4 decimals |

## Files added or changed

Code:

| File | Change |
|---|---|
| `src/mlb_kalshi/metrics.py` | New. MSPE (Brier), game-weighted MSPE, per-game MSPE, distance from Kalshi, log loss, and the game bootstrap. The module docstring states every formula. |
| `src/mlb_kalshi/simulate.py` | New. Vectorized Monte Carlo of half-innings and whole games under regular-season rules (bottom of the 9th skipped when home leads, walk-offs counting only the winning run unless a home run, automatic runner in extras). Accepts a different θ for each simulated game. |
| `src/mlb_kalshi/path_stats.py` | New. Exact path statistics from the absorbing chain (fundamental matrix, hitting probabilities, run distributions) and the same statistics measured on observed games. |
| `src/mlb_kalshi/model.py` | Adds `counts_from_export`, which rebuilds the count matrix from the committed `transitions_with_runs_*.csv`, so the simulation and timelines run without the 9 GB data set. Nothing else in the model changed. |
| `scripts/evaluate.py` | Uses `metrics.py`. Adds: game-weighted MSPE; RMS distance from Kalshi; `earlier_base` / `earlier_theta` forecasts that use only strictly earlier seasons, game by game; a prediction-timing table; per-game MSPE columns in `games.csv`; quote time and age on every observation; the committed `predictions_by_pa.csv.gz`. Kalshi prices and spreads are rounded to 4 decimals to remove floating-point noise (see the calibration note in [report §7.3](model_and_results.md#73-calibration)). Prints the output path instead of the whole report, which failed on Windows consoles. |
| `scripts/fit_baselines.py` | Writes `BASELINES.md` as UTF-8. On Windows the old code failed on the θ character and left the file empty. Output is otherwise unchanged. |
| `scripts/simulate.py` | New. Part A: exact recursion vs simulation (runs offline). Parts B–E: held-out validation of half-inning, by-state, by-inning, and whole-game statistics. |
| `scripts/game_timeline.py` | New. One game, plate appearance by plate appearance: chain with and without θ vs Kalshi, as CSV and plot. |
| `tests/test_simulate.py` | New. 8 tests: path statistics against closed forms, simulation against exact values, the walk-off rule, the count-export round trip, the MSPE definitions, and the MSPE identity. The suite now has 18 tests; all pass. |

Documents and results:

| File | Change |
|---|---|
| `docs/model_and_results.md` | Rewritten as the report: glossary (§1), formal Markov process (§4), θ (§5), timing and MSPE (§6), results (§7), simulation and held-out validation (§8), HMM plan (§9). |
| `docs/feedback_response.md` | This file. |
| `README.md` | New findings (timing, held-out validation), links to the glossary, simulation results and this file, the commands for the new scripts, the actual run time of the evaluation, and the new files in the layout table. |
| `docs/data_access.md` | Notes that numpy now also drives the simulation and matplotlib the game timelines. |
| `results/evaluation/` | Regenerated: `EVALUATION.md` (MSPE naming, timing table, game-weighted MSPE, distance from Kalshi, strictly-earlier rows), `summary.json`, `games.csv` (4 new columns). New: `predictions_by_pa.csv.gz`, one row per scored plate appearance (196,625 rows, 6.8 MB). |
| `results/simulation/` | New: `SIMULATION.md` and the CSV and JSON behind each table. |
| `results/timelines/` | New: BOS at SEA (2025-06-16, runs offline from `data/`) and BAL at LAD (2026-06-20, the report's worked example), each as CSV and PNG. |

Not changed: data collection, game reconstruction, quote alignment, the transition-matrix estimate, the θ tilt, and the win-probability recursion.

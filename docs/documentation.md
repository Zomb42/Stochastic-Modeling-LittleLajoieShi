# Documentation of changes

I made changes in two places: GitHub branches and the repository content.

## Git and GitHub

- **`main`:** now includes `derickInitial`, which holds the model and the original Kalshi comparison Daniele couldn't find. It was a fast-forward, so there's no merge commit.
- **`feedback`:** a new branch built on that `main`, with one commit, "updated according to email". The commit holds everything below.

## Report (`docs/model_and_results.md`)

I rewrote it to answer each point in Daniele's email:

1. **Glossary (§1):** three tables explaining baseball terms (plate appearance, walk-off, extra-inning runner…), Kalshi terms (ticker, bid/ask, midpoint, candle, spread…), and modeling terms (absorbing state, MSPE, bootstrap…).
2. **Markov process (§4):**
   - what one time step is: one plate appearance
   - the state: inning, half, outs, runners, score difference
   - the absorbing states (home win, away win)
   - the transition rules, including how games end
   - how the transition probabilities are estimated, and how win probability is calculated from them
   - why each variable is in or out of the state
3. **θ and the pregame odds (§5):**
   - which Kalshi quote counts as the pregame price
   - the formula that adjusts the transition probabilities, with a worked example
   - why each game has exactly one θ
   - how θ is fitted, step by step, and what θ means in runs per 9 innings
4. **Timing and MSPE (§6):**
   - forecasts are made once per plate appearance, a median of 3.1 minutes apart, not per minute or hour and not averaged over a season
   - MSPE written out as formulas, plus a game-weighted version, the gap to Kalshi, and its confidence interval
   - two example game plots
5. **Results (§7):** the Kalshi comparison, plus a new version trained only on earlier seasons. The model still ties Kalshi: MSPE 0.1576 vs 0.1573.
6. **Simulation and validation (§8), new:**
   - **Simulation check:** simulated games confirm the exact win-probability calculation.
   - **Daniele's suggested check:** with the matrix fitted on 2023–24 only, a runner reaches third base in 21.8% of half-innings, both in the model and in 2025–26 games it never saw.
   - **Where the model fails:**
     - it underestimates big innings
     - it ignores batting order across innings
     - it misreads extra-inning strategy
     - it produces too many one-run games and too few blowouts
7. **Two-level HMM (now §10):** written up as a plan; not implemented.

## Code

- **New modules:**
  - `src/mlb_kalshi/metrics.py`: MSPE and related measures, with the formulas written in the code
  - `src/mlb_kalshi/simulate.py`: Monte Carlo simulator that plays games one plate appearance at a time
  - `src/mlb_kalshi/path_stats.py`: statistics such as "runner reaches third", computed exactly from the model and measured on real games
- **New scripts:**
  - `scripts/simulate.py`: produces the simulation and validation results
  - `scripts/game_timeline.py`: plots one game, model vs Kalshi, plate appearance by plate appearance
- **`scripts/evaluate.py`:** now also outputs:
  - game-weighted MSPE and the distance from Kalshi
  - the earlier-seasons-only forecasts and a timing table
  - per-game MSPE
  - a file with every scored plate appearance (`predictions_by_pa.csv.gz`)
- **`scripts/fit_baselines.py`:** fixed a Windows bug that wrote `BASELINES.md` as an empty file.
- **`src/mlb_kalshi/model.py`:** added a loader so the simulations run from the committed matrix without the 9 GB data set.
- **`tests/test_simulate.py`:** 8 new tests; all 18 pass.

## Results and other docs

- **Results:** new `results/simulation/` and `results/timelines/`, plus regenerated `results/evaluation/`.
- **`docs/documentation.md`:** this summary of changes.
- **`README.md` and `docs/data_access.md`:** updated with the new findings, commands, file layout, and real run times.

## Verification

I re-downloaded all the data from scratch. Every count, every game's θ, and every MSPE number matches the earlier run exactly.

**Not done:** the HMM implementation, opening a pull request, and scheduling the meeting with Daniele.

## December 3 additions

- **Situational matrices and fading θ** (report §9, `results/situational/`): new `src/mlb_kalshi/situational.py`, `scripts/situational.py`, and `tests/test_situational.py` (7 tests). With one matrix and no fading, it reproduces the original forecasts to within 5 × 10⁻⁷.
- **`model.py`:** the per-row transition logic moved into `transition_of`; `transition_counts` gives the same counts.
- The report's sections 9–12 became 10–13.

## December 6 additions

- **Disagreements with Kalshi and a team case study** (report §10–11, `results/disagreement/`): new `scripts/disagreement.py`, which runs in seconds from committed files. It covers:
  - Brier score by half-inning, and how to read a score for a probability that moves;
  - the share of the model's disagreement that came true, by situation, in 2025 and 2026 separately;
  - an illustrative trading table, before fees;
  - wins above Kalshi's pregame expectation for all 60 team-seasons, with a luck simulation;
  - a case study of Milwaukee, Texas, and Colorado.
- **`metrics.py`:** added `disagreement_share` and `bootstrap_ratio`, with 3 new tests in `tests/test_simulate.py`.
- The report's sections 10–13 became 12–15.
- **Mock trading** (report §10.5): new `scripts/mock_trade.py`. It maps where the model wins by inning × score and inning × price, chooses cells on one season and trades them in the other, and adds team-based trades (hindsight and fair versions). Trades are at the midpoint; fees are mentioned but not applied.

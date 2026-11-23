# MLB in-game win probability and Kalshi: project direction

Updated November 22, 2026. **Baseball is the chosen direction** for the Little, Lajoie, and Shi stochastic-modeling project. The original NFL project outline remains useful background; the sport and research emphasis below supersede that earlier draft. Start with [README.md](../README.md) and [data_access.md](data_access.md) for collaborator setup. The current public-data workflow requires no API keys.

## Central question

**How well does an absorbing Markov-chain model of baseball game states estimate in-game win probabilities, and how do its forecasts compare with Kalshi market prices across different game situations?**

The primary goals are to build and explain the stochastic model, evaluate out-of-sample forecast accuracy and calibration, and understand systematic differences between model probabilities and observed market prices. The study remains valuable if the market outperforms the model, if forecasts are similarly accurate, or if no profitable strategy is found.

## Role of latency and trading

**We are not primarily seeking latency arbitrage.** We do not need to observe an event before other traders or exploit a faster data feed for this project to succeed. Our main comparison uses game states and market observations that reflect the same recorded information, with conservative timing and sensitivity checks.

Price adjustment after runs, outs, and other events can be a secondary descriptive analysis. Delayed market adjustment or a possible latency opportunity could emerge as an exploratory finding, but it is not assumed, promised, or required. A lag between recorded timestamps is not by itself evidence of a tradable edge: source timestamps, feed delivery, quote aggregation, revisions, liquidity, and other intervening plays can all matter.

If the secondary betting analysis is retained, test whether persistent discrepancies survive spreads, applicable fees, and conservative execution assumptions. Use paper simulations and a bankroll/risk-of-ruin model to connect with the random-walk material. A profitable result is not a success criterion, and midpoint prices are not assumed executable. An actual latency-arbitrage study would require additional high-resolution quotes and contemporaneous receive-time records beyond the current historical candles.

## Why baseball

Baseball is event-driven and has discrete state variables. Begin at the plate-appearance level with

```text
state = (inning, top/bottom, outs, occupied bases, score difference)
```

There are 24 base/out combinations within a half-inning: eight base configurations times three out counts. This is a component of the full-game model, not the whole state space. Learn transitions and runs scored from earlier play-by-play, carry score and inning forward, and make home and away wins absorbing outcomes. Handle inning boundaries, walk-offs, and regular-season versus postseason extra innings explicitly.

Most variables do not need arbitrary bins. A finite implementation may still need a documented score-range truncation or extra-inning approximation. Player and pitcher effects remain possible extensions.

## Model as implemented

Code: `src/mlb_kalshi/model.py`. This replaces the open questions in the original pregame-adjustment outline.

- **Baseline matrix.** The model counts plate-appearance transitions from one base/out state to the next (24 states, plus "three outs") and the runs scored on each. Counts are pooled over innings, halves, and score, then divided by row totals. A plate appearance that ended the game before the third out (a walk-off or a called game) is dropped, because its full outcome is unknown.
- **Win probability.** For each state, the half-inning chain gives the distribution of runs scored in the rest of that half-inning. A backward recursion over innings and score difference then turns those run distributions into P(home win), using regular-season rules:
  - The bottom of the 9th or later is skipped if the home team leads.
  - A walk-off only requires home's runs to exceed the deficit.
  - Extra innings start with a runner on 2nd. Because every extra inning is identical, the probability of winning from a tie in extras has a closed form.
  - With θ = 0, the first-pitch probability is exactly 50%.
- **θ (pregame strength).** θ tilts each transition by its run value, `v = runs + RE(next) − RE(current)`, where RE is the expected runs for the rest of the half-inning. Each probability is multiplied by `exp(+θ·v)` when the home team bats and `exp(−θ·v)` when the away team bats, then each row is renormalized to sum to 1. A negative θ means the away team is favored.
  - For each game and window, θ is the value that makes the first-pitch home win probability equal the last pregame Kalshi midpoint. That price is known before the first pitch, so no outcome information leaks in.
  - The model and Kalshi therefore agree at first pitch. The test is whether the chain updates with the game the way the market does.
  - The no-θ baseline is scored too, to show how much the pregame price is worth.
  - Check on scale: a 60% favorite corresponds to about 5.0 vs 4.0 runs per 9 innings, consistent with the Pythagorean rule of thumb.
- **Known simplification.** θ is constant all game, although starting pitchers leave. Watch whether the model–Kalshi gap grows in late innings.

## Training windows and overlap

Baseline windows: 2023, 2023–24, 2023–25, 2026, and 2023–26. Every window includes 2023 or later, which is after the 2023 pitch-clock, shift-ban, and base-size rule changes. Training uses every usable regular-season game, **including the games we evaluate on**. This is acceptable because the matrix is a league-wide table of a few hundred probabilities estimated from roughly 180,000 plate appearances per season. One game is about 0.04% of a season, and the table contains nothing about which team won.

Two things would make held-out games necessary:
1. tuning anything (smoothing, the θ rule, score caps) to evaluation outcomes;
2. adding many parameters, for example per team, per pitcher, or by inning and score.

A same-season window also "knows" that season's scoring level, which traders did not know as the season unfolded. Only **strictly earlier** pairs support a real-time "model beats market" claim:
- 2023 or 2023–24 → 2025 games;
- any window through 2025 → 2026 games.

`scripts/evaluate.py` labels each pair as strictly earlier or same season. Comparing 2023–24 with 2026 on the 2026 games shows directly whether the overlap matters.

## First results (November 22, 2026)

Full tables: [BASELINES.md](../results/baselines/BASELINES.md) and [EVALUATION.md](../results/evaluation/EVALUATION.md). The evaluation covers 4,291 Kalshi-linked 2025–26 regular-season games and 196,625 aligned plate appearances. The 189 excluded games are early-2025 games with no qualifying pregame quote.

- **Seasons look alike.** Runs per 9 innings range from 4.35 to 4.58. All five windows score the same to four decimal places, so the choice of training window does not matter in practice, and neither does the train/evaluation overlap.
- **With θ, the chain nearly ties Kalshi.** Brier score is 0.1576 vs 0.1573 over both seasons. The gap of +0.0003 has a 95% interval of −0.0001 to +0.0007, so it is not clearly different from zero. On strictly-earlier pairs the gap is +0.0004 for 2025 and +0.0003 for 2026.
- **Without θ, the chain is clearly worse** (gap +0.0019, interval +0.0006 to +0.0032), so the pregame price carries real information.
- **The model's price moves with Kalshi's.** This compares the 2023–26 θ model with Kalshi at the same plate appearance.
  - The mean absolute gap is 1.6¢, 70% of observations are within 2¢, and 96% are within 5¢.
  - Changes between consecutive observations correlate at 0.97, and a regression of Kalshi's change on the model's change has slope 0.98.
  - When the model moves at least 5¢, Kalshi moves in the same direction 99% of the time.
  - Matrix exports: `results/baselines/transition_matrix_2023-26.csv` (24×25, runs collapsed) and `transitions_with_runs_2023-26.csv`.
- **The gap does not grow in late innings** (+0.0002, +0.0005, and +0.0004 for innings 1–3, 4–6, and 7–9). Holding θ constant all game does not show up as a problem at this level of detail.
- **Calibration.** Both forecasts are well calibrated. The model slightly overrates home teams when they are underdogs: mean forecast 0.15 vs 0.13 observed, and 0.35 vs 0.33.

## What the data investigation establishes

- The public game-winner catalogs contain 4,693 distinct settled MLB event identifiers, compared with 489 NFL events, as of the saved October 27 snapshot. These totals precede cleaning of special events and exceptions.
- MLB game-market history reaches April 16, 2025. The earliest sample is sparse; five later games tested from June 2025 through October 2026 have complete in-game minute endpoints and 1-cent median quoted spreads.
- 4,562 distinct MLB games pass date/team/final-winner matching. Six complete games have now been reconstructed and checked against the saved MLB feed at every plate appearance. That does not establish full cleaned coverage of all 4,562 games.
- The six-game alignment audit checks 441 plate appearances and 39 run-producing episodes with zero score, out, or base-occupancy reconstruction mismatches and zero timestamp-order warnings. It retains 241 pre-plate-appearance observations under the initial same-state, quote-age, and 5-cent spread rules. Fixed 30- and 60-second safety lags retain 124 and 120, respectively.

The full audit, timelines, scoring-event tables, and exclusions are in [ALIGNMENT_AUDIT.md](../results/pilot_alignment/ALIGNMENT_AUDIT.md). Source and catalog details are in [sport_selection.md](sport_selection.md).

## Matching and information timing

Match actual games by date, teams, and game number/time when necessary. Deduplicate multiple market identifiers referring to the same game. Normalize all event timestamps to UTC and all prices to a consistent home-team perspective.

Reconstruct the state sequentially from completed events. Pre-play prediction inputs must not include the outcome, final count, post-play scores, later runner movements, or revised information that would only be known after the decision point. Historical corrected feeds do not establish real-time availability.

For the initial minute-candle design, anchor an observation immediately before a plate appearance's first pitch. Use a strictly earlier completed candle, and keep it only if the preceding plate appearance and any subsequent recorded state changes were already complete at the candle endpoint. This avoids comparing a new game state to a price from before that state existed. The initial quote-age limit is 60 seconds and the maximum spread is 5 cents; these are provisional quality rules, not tuned performance thresholds. Repeat with fixed safety lags and report how selection changes the sample.

Scoring-event plots are diagnostic. Their windows can contain other plays and should not be interpreted as isolated causal responses or latency-arbitrage signals. No clock offset has been optimized to make price jumps align with game events.

## Analysis plan

1. **Validate and freeze the sample.** *(Done for training: 4,859 of 4,860 games from 2023–24 reconstruct, including extra innings and intentional walks; the one exclusion is a rain cancellation.)* Expand the six-game audit, explicitly test extra innings, walk-offs, doubleheaders, and suspended/rescheduled games, and audit per-state selection rates. Restrict exceptional settlements or model their contractual payoff separately.
2. **Estimate transitions.** Specify the pregame adjustment using training data and document pooling, smoothing, truncation, and absorbing outcomes. Check that the model reaches absorption and that its probabilities are sensible in obvious endgame states.
3. **Evaluate forecasts.** Use later held-out games and compare model and Kalshi forecasts with Brier scores, log loss, and calibration plots. Normalize the timing and perspective of any third-party win-probability baseline before including it. Bootstrap by game and avoid treating correlated plate appearances as independent outcomes.
4. **Explain differences.** Break results down by inning, score, base/out state, quote quality, and pregame strength. Model-market disagreement alone does not prove market mispricing; omitted player information and model approximation can explain it.
5. **Secondary economic/risk analysis.** If feasible, simulate conservative paper decisions and bankroll paths after spread/fees. Keep exploratory event-response or latency findings separate from the primary calibration conclusions.

## Proposal wording

> We will develop an absorbing Markov-chain model of MLB game states and evaluate its in-game win probabilities against historical Kalshi prices. We will use pregame odds to adjust transition probabilities for team strength and compare the adjusted forecasts with the baseline chain and in-game market midpoints. The main objective is to study forecast calibration, accuracy, and systematic differences across game situations using conservatively aligned observations. We are not primarily pursuing latency arbitrage: possible delayed market adjustment may be explored as a secondary finding, but neither a latency advantage nor a profitable trading strategy is required for the project. Any paper-trading and bankroll analysis will account for spreads, applicable fees, and uncertainty about execution.

Disclose AI assistance as required by the course, and ensure the team can explain the code, state definitions, timing rules, and conclusions. The baseline model and evaluation scripts now exist; results are in `results/baselines/` and `results/evaluation/`.

# Markov-chain win probability vs Kalshi: model and results

Updated November 23, 2026. Full generated tables: [BASELINES.md](../results/baselines/BASELINES.md) and [EVALUATION.md](../results/evaluation/EVALUATION.md).

## Question and answer

**How well does an absorbing Markov chain of baseball game states predict in-game win probability, compared with Kalshi prices?**

The model starts each game at Kalshi's pregame price, then updates using only the game state. From there it nearly ties the market. Over 4,291 games from 2025–26:

- **Brier score:** the model gets 0.1576 and Kalshi 0.1573. The 95% interval for the difference contains zero.
- **Price movement:** the model's in-game price is usually within 2¢ of Kalshi's, and its plate-by-plate changes correlate with Kalshi's at 0.97.
- **Training years:** the choice of training years makes no measurable difference.

## Data

| | Games | Usable | Plate appearances |
|---|---|---|---|
| MLB play-by-play, 2023–24 | 4,860 regular-season | 4,859 (1 rain cancellation) | 367,409 |
| MLB play-by-play, 2025–26 | 4,860 regular-season | 4,859 (1 feed without a final score) | 367,715 |
| Kalshi game markets, 2025–26 | 4,480 | 4,291 | 196,625 aligned observations |

The 189 Kalshi games that were dropped are all from 2025 and have no qualifying pregame quote (see the timing rules below). Sources are the public MLB Stats API and the Kalshi REST API; no credentials are needed ([data_access.md](data_access.md)).

Every game is rebuilt plate appearance by plate appearance and checked against MLB's recorded outs, runners, and score. Two feed details needed special handling:
- **Automatic intentional walks** have no pitches.
- **The extra-inning runner on 2nd** is recorded as a `runner_placed` event, not as a runner movement.

## Model

Code: [`src/mlb_kalshi/model.py`](../src/mlb_kalshi/model.py).

### State

The full game state is (inning, top/bottom, outs, bases, home − away score). That is about 39,000 states, plus two absorbing outcomes: home win and away win. Each full state has its own P(home win).

### Step 1: transition matrix (estimated from data)

**Assumption:** a plate appearance's outcome depends only on outs and runners, not on the inning, the score, or the players.

Under that assumption, the transition probabilities live on 24 states: 3 out counts × 8 base configurations, plus "3 outs," which ends the half-inning. Each probability is a count of observed transitions divided by the row total.

Example row, from 0 outs with the bases empty (2023–26, 178,662 plate appearances):

| Next state | Runs | Probability |
|---|---|---|
| 1 out, empty | 0 | 68.3% |
| 0 out, runner on 1st | 0 | 23.3% |
| 0 out, runner on 2nd | 0 | 4.6% |
| 0 out, empty (home run) | 1 | 3.3% |
| 0 out, runner on 3rd | 0 | 0.4% |

- **Runs are not a separate parameter.** Each plate appearance adds exactly one to outs + runners + runs. So within a half-inning, the runs scored follow from the start and end states.
- **Dropped plate appearances.** Those that ended a game before the third out (walk-offs) are left out, because the play was cut short.
- **Exports.** The full matrix is in [transition_matrix_2023-26.csv](../results/baselines/transition_matrix_2023-26.csv), and every transition with its run count is in [transitions_with_runs_2023-26.csv](../results/baselines/transitions_with_runs_2023-26.csv).

### Step 2: win probability (calculated, not estimated)

P(home win) from a state is the share of games home would win if you replayed the rest of the game many times, drawing each plate appearance from the matrix. The code computes this exactly; a 100,000-game simulation agrees to within ±0.003.

1. **Runs per half-inning.** From each of the 24 states, compute the distribution of runs scored before the third out by conditioning on the next plate appearance:
   R_s(k) = Σ P(s → s′, r) · R_s′(k − r)
2. **Backward over innings.** Half-innings are independent given the score. Let W(inning, half, d) be the probability that home wins when that half-inning starts with home ahead by d. Then:
   - Top of inning i: W_top(i, d) = Σ_k P(away scores k) · W_bot(i, d − k)
   - Bottom of inning i: W_bot(i, d) = Σ_k P(home scores k) · W_top(i + 1, d + k)

   The calculation works backward from the 9th inning. In the bottom of the 9th or later, home wins by scoring more than the deficit. A tie goes to extra innings, and the bottom half is not played if home already leads.
3. **Extra innings.** Every extra inning starts with a runner on 2nd and is identical to the others. So P(home wins | tied entering extras) = P(home outscores away in an inning) / (1 − P(tie)).
4. **Mid-inning states.** These use the run distribution from the current base/out state, then the same next step.

Worked example: bottom of the 9th, 1 out, runner on 2nd, home down 1. The chance of 2 or more runs is 16.4%, and the chance of exactly 1 run is 23.5%, which leads to extras won with probability 0.50. So P(home win) = 0.164 + 0.235 × 0.50 = **0.281**.

### θ: pregame team strength

The baseline treats both teams as average, so every game starts at 50%. θ is one number per game that tilts the plate-appearance probabilities toward the stronger team.

- **Run value.** Each transition has a run value v = runs + RE(next) − RE(current), where RE is the expected runs for the rest of the half-inning. For example, a single from 0 outs with the bases empty has v = +0.39, and an out has v = −0.23.
- **Tilt.** While home bats, each probability is multiplied by e^(θ·v). While away bats, it is multiplied by e^(−θ·v). Each row is then rescaled to sum to 1, and θ < 0 means the away team is favored.
- **Fitting θ.** For each game, θ is chosen so the model's first-pitch P(home win) equals the last pregame Kalshi midpoint. The curve always increases with θ, so the answer is unique. θ is fitted again for each training window, and every game reproduces its pregame price to within 0.001.
- **Scale check.** A 60% favorite needs θ ≈ 0.057, which corresponds to about 5.0 vs 4.0 runs per 9 innings. That agrees with the Pythagorean runs-to-wins rule.
- **What this means for the test.** The model and Kalshi agree at first pitch by design, so the evaluation tests how each one updates during the game. θ then stays fixed for the whole game.

Example game: BAL at LAD, 2026-06-20. Kalshi had LAD at 71.5% before the game, which gives θ = 0.129. BAL won.

| Moment | Score (LAD − BAL) | No θ | With θ | Kalshi |
|---|---|---|---|---|
| Top 1, 0 out, empty | 0 | .500 | .715 | .715 |
| Top 3, 1 out, empty | −1 | .407 | .603 | .625 |
| Bottom 5, 2 out, runner on 1st | −3 | .156 | .277 | .225 |
| Bottom 9, 2 out, runners on 1st and 3rd | −1 | .201 | .266 | .255 |

## Evaluation design

- **Observations.** One observation is taken just before each plate appearance's first pitch. The Kalshi price is the bid-ask midpoint of the last 1-minute candle that meets three conditions:
  - it ended strictly before the first pitch;
  - it ended after the previous play's state changes;
  - it is at most 60 seconds old, with a spread of at most 5¢.

  The pregame price follows the same age and spread rules.
- **Forecasts.** Kalshi, and the chain with and without θ for each of five training windows: 2023, 2023–24, 2023–25, 2026, and 2023–26.
- **Scores.**
  - Brier score: the mean squared error of the probability against the 0/1 outcome. Lower is better, and a constant 50% forecast scores 0.25.
  - Log loss.
  - Calibration: how often a forecast of p% actually wins.

  Plate appearances within a game are correlated, so 95% intervals come from resampling whole games (1,000 bootstrap draws).
- **Training on the evaluation games.** The matrix is a league-wide table of a few hundred probabilities from about 180,000 plate appearances per season. One game is about 0.04% of a season, and the table holds no information about who won. Only "strictly earlier" pairs, where all training seasons come before the evaluation season, support a real-time claim against the market: 2023 or 2023–24 → 2025, and 2023–25 → 2026. The same-season windows score identically to these, so the overlap has no visible effect. Held-out games would become necessary if we tuned anything on evaluation outcomes, or added per-team, per-pitcher, or per-inning parameters.

## Results

### Accuracy

Gap = model Brier − Kalshi Brier, with the 95% interval in parentheses.

| Evaluation games | Kalshi Brier | Chain with θ: gap | Chain, no θ: gap |
|---|---|---|---|
| 2025 (1,917 games), trained 2023–24 | 0.1583 | +0.0004 (−0.0002, +0.0010) | +0.0012 (−0.0006, +0.0032) |
| 2026 (2,374 games), trained 2023–25 | 0.1566 | +0.0003 (−0.0002, +0.0008) | +0.0024 (+0.0011, +0.0040) |
| All (4,291 games), trained 2023–26 | 0.1573 | +0.0003 (−0.0001, +0.0007) | +0.0019 (+0.0006, +0.0032) |

1. **With θ, the chain and Kalshi are statistically indistinguishable.** Kalshi is ahead by 0.0003, about 0.2% of the score. Log loss tells the same story: 0.4704 for the model vs 0.4694 for Kalshi.
2. **Without θ, the chain is clearly worse over all games.** The pregame price carries information that the game state alone does not.
3. **Training window does not matter.** All five windows give the same Brier score to four decimals. Runs per 9 innings by season are 4.58, 4.35, 4.41, and 4.44 (2023–26), and run expectancy differs across seasons by at most 0.13 runs, in rare states.
4. **The gap is stable through the game.** It is +0.0002 in innings 1–3, +0.0005 in innings 4–6, +0.0004 in innings 7–9, and −0.0031 (−0.0066, +0.0006) in extra innings, which has only 1,580 observations. Holding θ fixed all game does not visibly hurt late-game accuracy.

### Price movement (2023–26 window with θ, against Kalshi at the same plate appearance)

| Measure | Value |
|---|---|
| Mean / median absolute gap | 1.6¢ / 1.1¢ |
| Share within 2¢ / 5¢ | 71% / 96% |
| Correlation of consecutive changes | 0.971 |
| Slope of Kalshi change on model change | 0.98 |
| Same direction when the model moves at least 5¢ | 99.3% |

### Calibration

Both forecasts are close to the diagonal. The one consistent lean is in the 10–40% and 60–70% bins, where both overstate the home team: the model by 2.1–2.3 points, and Kalshi by 0.1–1.5 points. Bins at or above 70%, and the 40–60% range, are within about 1 point for both. Full table: [EVALUATION.md](../results/evaluation/EVALUATION.md#calibration-all-seasons).

## Limitations

- **One matrix for every situation.** The model ignores players, pitching changes, and late-game strategy such as closers, bunts, and intentional walks. θ is fixed for the whole game.
- **Data coverage.** Only regular-season games are included. Walk-off plate appearances are excluded from the matrix counts (401 in 2023–24).
- **Price data.** Kalshi prices are 1-minute candle midpoints, not tick data or executable prices. Nothing here is a trading result.
- **Same-season scoring level.** Same-season windows "know" that season's scoring level. This had no measurable effect.

## Possible next steps

1. **Direct check of the assumptions.** Compare the calculated P(win) with observed win rates in full states that have enough data.
2. **Late-and-close matrix.** Fit a separate matrix for innings 7 and later with the score within 2 runs, and see whether it closes the late-inning gap.
3. **Starting-pitcher effect.** Let θ fade after the starter's typical exit, and see whether that removes the lean toward home underdogs.
4. **Secondary.** Paper-trade the model–market gaps after spreads, keeping in mind that midpoints are not executable.

## Reproduce

See the [README](../README.md#reproduce-the-results). An evaluation run takes about 2 minutes once the data has been collected.

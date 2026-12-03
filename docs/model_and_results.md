# Markov-chain win probability vs Kalshi: model and results

Little, Lajoie, and Shi. Updated December 3, 2026.

Generated tables: [EVALUATION.md](../results/evaluation/EVALUATION.md) (model vs Kalshi), [SIMULATION.md](../results/simulation/SIMULATION.md) (simulation and held-out validation), [SITUATIONAL.md](../results/situational/SITUATIONAL.md) (situational matrices and fading θ), [BASELINES.md](../results/baselines/BASELINES.md) (transition matrices by season). Summary of changes made for the November review: [documentation.md](documentation.md).

**Contents**

1. [Terms used in this report](#1-terms-used-in-this-report)
2. [Question and answer](#2-question-and-answer)
3. [Data](#3-data)
4. [The Markov process](#4-the-markov-process)
5. [Pregame odds and the strength parameter θ](#5-pregame-odds-and-the-strength-parameter-θ)
6. [How predictions are made and scored](#6-how-predictions-are-made-and-scored)
7. [Results: Markov chain vs Kalshi](#7-results-markov-chain-vs-kalshi)
8. [Simulation results and validation on held-out games](#8-simulation-results-and-validation-on-held-out-games)
9. [Situational matrices and a fading θ](#9-situational-matrices-and-a-fading-θ)
10. [Planned extension: two-regime hidden Markov model](#10-planned-extension-two-regime-hidden-markov-model)
11. [Limitations](#11-limitations)
12. [Next steps](#12-next-steps)
13. [Reproduce](#13-reproduce)

## 1. Terms used in this report

### Baseball

| Term | Meaning |
|---|---|
| Plate appearance (PA) | One batter's turn at bat. It ends when the batter reaches base, makes an out, or the third out is made on the bases during it. **The PA is the model's time step.** |
| Inning, top, bottom | A game has 9 innings. In each, the away team bats first (the *top* half) and the home team bats second (the *bottom* half). Each half is a *half-inning*. |
| Out | A half-inning ends at the third out. "0 out", "1 out", "2 out" count outs so far in the half-inning. |
| Bases, runner | First, second, and third base (1B, 2B, 3B). A batter who reaches base becomes a runner and scores a **run** by reaching home plate. |
| Base notation | Three characters for 1st, 2nd, 3rd: `___` empty, `1__` runner on 1st, `_2_` runner on 2nd, `1_3` runners on 1st and 3rd, `123` bases loaded. "1 out, `_2_`" means one out and a runner on 2nd. |
| Base/out state | The pair (outs, runners). There are 3 × 8 = 24 of them. |
| Scoring position | A runner on 2nd or 3rd, who usually scores on a single. |
| Home run (HR) | The batter hits the ball over the fence. The batter and every runner score. |
| Walk-off | The home team takes the lead in the bottom of the 9th inning or later. The game ends at once, and only the winning run counts unless the play was a home run. |
| Bottom of the 9th not played | If the home team leads after the top of the 9th, it has already won, and the bottom half is skipped. |
| Extra innings | Played when the score is tied after 9 innings, until one team leads at the end of an inning. In the regular season, every extra half-inning starts with a runner placed on 2nd base (the *automatic runner*, in force since 2020 and permanent since 2023). |
| Intentional walk | The defense sends the batter to first base on purpose. Since 2017 it needs no pitches. |
| Stolen base, caught stealing | A runner advances, or is put out, while a pitch is being thrown. These happen inside a PA and are folded into that PA's transition. |
| Starting pitcher, reliever, closer | The starter pitches first, usually for 5–6 innings. Relievers follow; the closer usually pitches the last inning of a close game. |
| Run expectancy, RE(s) | Average number of runs scored from base/out state s until the half-inning ends. RE(0 out, `___`) ≈ 0.49. |
| Run value | Runs scored on a PA plus the change in run expectancy it causes: v = r + RE(next state) − RE(current state). A single with the bases empty and no outs is worth +0.39; an out in that state is worth −0.23. |
| Regular season | 162 games per team, 2,430 games per season. Postseason games are excluded from this study. |
| gamePk | MLB's numeric identifier for one game. |
| Game feed | The MLB Stats API record of one game: every pitch, play, and runner movement, with timestamps. |

### Kalshi and market data

| Term | Meaning |
|---|---|
| Kalshi | A U.S. exchange, regulated by the CFTC, that lists contracts on real-world events. |
| Event contract (market) | A contract that pays $1 if a stated event happens and $0 if not. Its price, between $0.01 and $0.99, is read as the market's probability of the event. |
| KXMLBGAME | Kalshi's series of MLB game-winner markets. Each game has two markets, one per team. |
| Ticker | Name of one market. `KXMLBGAME-25JUN16BOSSEA-SEA` = series `KXMLBGAME`, game `25JUN16BOSSEA` (June 16, 2025, Boston at Seattle), contract `SEA` (pays $1 if Seattle wins). |
| YES / NO | Buying YES on `SEA` pays if Seattle wins. Buying NO on `SEA` pays if Seattle loses. |
| Bid, ask | The highest price a buyer is currently offering, and the lowest price a seller is currently asking. |
| Midpoint | (bid + ask) / 2. Our reading of the market's probability. |
| Spread | ask − bid. A wide spread means a thin or uncertain market. We use quotes with a spread of at most 5¢. |
| ¢ (cent) | $0.01 of price, which is 0.01 of probability. "The model is within 2¢ of Kalshi" means within 0.02 in probability. |
| Candle (candlestick) | A one-minute summary of a market: the opening, high, low, and closing bid, ask, and trade price in that minute. We use each minute's closing bid and ask. |
| Quote age | Seconds between the end of the candle we use and the moment of the forecast (the first pitch of a PA). |
| Home-team price | Every price is converted to P(home team wins). If the sampled contract is for the away team, home bid = 1 − away ask and home ask = 1 − away bid. |
| Pregame price | The last qualifying midpoint before the game's first pitch. |
| Settlement | Resolution of the market after the game: YES holders receive $1 if their team won. |
| Historical cutoff | Kalshi's moving date boundary: older markets are served from separate "historical" API routes. It does not limit what history exists. |

### Modeling and statistics

| Term | Meaning |
|---|---|
| Markov chain | A random sequence of states X₀, X₁, X₂, … in which the next state depends only on the current state, not on how the chain got there (the *Markov property*). |
| State space | The set of all states the chain can be in. |
| Transition matrix, kernel | The table of probabilities P(x → y) of moving from state x to state y in one step. Each row sums to 1. |
| Absorbing state | A state the chain never leaves. Here: "home team wins", "away team wins", and, within a half-inning, "3 outs". Every other state is *transient*. |
| Absorption probability | The probability of eventually ending in a given absorbing state. P(home win) is an absorption probability. |
| First-step analysis, backward induction | Computing absorption probabilities by conditioning on the next step: W(x) = Σ_y P(x → y) W(y). |
| Fundamental matrix | N = (I − Q)⁻¹ for the transient block Q. N[a, b] is the expected number of visits to state b starting from a. |
| Hitting probability | The probability that the chain visits a given set of states before it is absorbed. |
| Monte Carlo simulation | Estimating a probability by playing the chain forward many times with random draws and counting outcomes. |
| θ (theta) | One number per game measuring how much stronger the home team is than the away team. θ = 0 means equal teams. Fitted to Kalshi's pregame price (section 5). |
| Exponential tilting | Reweighting each transition probability by e^(θ·v) and renormalizing. This is how θ enters the chain. |
| MSPE, Brier score | Mean squared prediction error: the average of (forecast − outcome)², with outcome 1 for a home win and 0 otherwise. Lower is better; a constant 50% forecast scores 0.25. "Brier score" is the usual name for the MSPE of a probability. |
| Log loss | The average of −log(probability assigned to what happened). Punishes confident misses more than MSPE does. |
| Calibration | Whether events forecast at p% happen p% of the time. |
| Game bootstrap | Confidence intervals built by resampling whole games with replacement, because forecasts within one game share the same outcome. |
| Training window | The seasons used to estimate the transition matrix (for example, 2023–24). |
| Held out, out of sample | Data never used to fit anything in the model being tested. |
| Strictly earlier | A training window whose seasons all come before the season being evaluated, as a forecaster would have had in real time. |
| z-score | (observed − expected) / standard error. Values beyond ±2 happen by chance about 5% of the time. |
| Hidden Markov model (HMM) | A Markov chain whose state is partly unobserved; the unobserved part (the *regime*) is inferred from what is observed. |

## 2. Question and answer

**How well does an absorbing Markov chain of baseball game states predict in-game win probability, compared with Kalshi prices?**

The model starts each game at Kalshi's pregame price, then updates at every plate appearance using only the game state. From there it nearly ties the market. Over 4,291 games from 2025–26 (196,625 plate appearances):

- **Accuracy.** MSPE (Brier score) is 0.1576 for the model and 0.1573 for Kalshi. The 95% interval for the difference contains zero. Trained only on seasons before each evaluation season, the gap is the same.
- **Price movement.** The model's in-game price is usually within 2¢ of Kalshi's, and its changes from one plate appearance to the next correlate with Kalshi's at 0.97.
- **Pregame odds matter.** Without θ the model starts every game at 50% and is clearly worse.
- **Held-out validation.** Fitted on 2023–24 only, the chain reproduces average half-innings in 2025–26 almost exactly: a runner reaches third base in 21.8% of half-innings in both. It misses in specific places: it underestimates runs after the first batters of an inning reach base, ignores lineup order across innings, misreads extra-inning strategy, and produces too many one-run games and too few blowouts (section 8).
- **Situational matrices and a fading θ.** Splitting the matrix by inning and score shows a real late-game effect: in innings 7–9, trailing teams score 0.10 fewer runs per half-inning than leading teams, even in evenly matched games. Nine matrices fix most of the simulated one-run-game and blowout misses, but forecasts improve by only 0.0001 (not significant). A θ that fades during the game does not help (section 9).

## 3. Data

| | Games | Usable | Plate appearances |
|---|---|---|---|
| MLB play-by-play, 2023–24 (training) | 4,860 regular-season | 4,859 (1 rain cancellation) | 367,409 |
| MLB play-by-play, 2025–26 (training and held-out validation) | 4,860 regular-season | 4,859 (1 feed without a final score) | 367,715 |
| Kalshi game markets, 2025–26 (evaluation) | 4,480 | 4,291 | 196,625 aligned observations |

The 189 Kalshi games that were dropped are all from 2025 and have no qualifying pregame quote (section 5.2). Sources are the public MLB Stats API and the Kalshi REST API; no credentials are needed ([data_access.md](data_access.md)).

Every game is rebuilt plate appearance by plate appearance and checked against MLB's recorded outs, runners, and score after every play; the six-game pilot found zero mismatches ([ALIGNMENT_AUDIT.md](../results/pilot_alignment/ALIGNMENT_AUDIT.md)). Two feed details needed special handling: automatic intentional walks have no pitches, and the extra-inning runner on 2nd is recorded as a `runner_placed` event, not as a runner movement.

## 4. The Markov process

Code: [`src/mlb_kalshi/model.py`](../src/mlb_kalshi/model.py).

### 4.1 Time index

Time is counted in plate appearances, not in minutes. For one game, t = 0, 1, 2, … indexes its plate appearances in order, and X_t is the game state **at the first pitch of plate appearance t**. Baseball has no game clock, and the state changes only through plays, so the plate appearance is the natural step. At the first pitch of a PA the ball-strike count is always 0–0, which removes the count from the state.

### 4.2 State space

The game state is

$$X_t = (I_t,\ H_t,\ O_t,\ B_t,\ D_t)$$

| Component | Values | Meaning |
|---|---|---|
| I, inning | 1, 2, …, 9, and 10 for every extra inning | Extra innings are identical under the rules (same start state, same end rule), so one value covers all of them |
| H, half | top, bottom | Which team bats: away in the top, home in the bottom |
| O, outs | 0, 1, 2 | Outs so far in the half-inning |
| B, runners | 8 configurations, coded b = 1·[1B] + 2·[2B] + 4·[3B] ∈ {0, …, 7} | Which bases are occupied |
| D, score difference | home runs − away runs, −40 to +40 | Only the difference decides the winner; ±40 is never reached in practice |

Two absorbing states end the game: **home win** and **away win**. The transient states number 10 × 2 × 3 × 8 × 81 = 38,880.

Within a half-inning only (O, B) changes, plus runs. The pair s = (O, B) takes 24 values, indexed s = 8·O + b, and a 25th state, **END** (three outs), absorbs the half-inning.

### 4.3 Why this state space

The state must contain everything that changes the probability of winning and nothing whose effect we cannot estimate.

- **Outs and runners** set how many runs the batting team can still score this half-inning. These 24 states are the standard base/out states of baseball analysis.
- **Inning and half** set how many scoring chances each team has left and which rules apply (bottom of the 9th skipped, walk-off, automatic runner in extras).
- **Score difference** decides the winner. The absolute score adds nothing once the difference is known, under the assumption below.

Left out, and why:

| Left out | Reason |
|---|---|
| Ball-strike count | Always 0–0 at a PA's first pitch, which is when forecasts are made |
| Batter, pitcher, lineup position | 24 states × hundreds of players leaves almost no data per cell. Team quality for the whole game enters through θ (section 5) |
| Pitch count, bullpen use, fatigue | Not in the play-by-play state; a known limitation (section 11) |
| Clock time | Baseball has no clock; time between PAs carries no information about the winner once the state is known |

**Modeling assumption.** The outcome of a plate appearance depends only on the current base/out state: not on the inning, the score, which team bats (before θ), or the history of the game. Under this assumption one 24-state kernel generates every transition of the full 38,880-state chain. Section 8 tests the assumption on held-out games.

### 4.4 Transition law

**Half-inning kernel.** For base/out states s, s′ and runs r ∈ {0, …, 4} scored on the PA:

$$P(s \to s',\ r) = \Pr(S_{t+1} = s',\ R_{t+1} = r \mid S_t = s), \qquad \sum_{s',\,r} P(s \to s',\ r) = 1$$

Runs are not a free parameter: every PA adds exactly one to outs + runners on base + runs scored, so for s′ ≠ END the run count follows from s and s′. A PA that ends the half-inning can score runs before the third out, so r is kept explicitly.

**Full-game transitions.** Write σ = −1 when the away team bats (top) and σ = +1 when the home team bats (bottom). From X_t = (i, h, s, d), draw (s′, r) from the batting team's tilted kernel (section 5) and set d′ = d + σ·r. Then:

| Condition | Next state X_{t+1} |
|---|---|
| h = bottom, i ≥ 9, d′ > 0 | **home win** (walk-off) |
| s′ ≠ END | (i, h, s′, d′) |
| s′ = END, h = top, i ≥ 9, d′ > 0 | **home win** (bottom half not played) |
| s′ = END, h = top, otherwise | (i, bottom, start(i), d′) |
| s′ = END, h = bottom, i ≥ 9, d′ < 0 | **away win** |
| s′ = END, h = bottom, otherwise | (min(i + 1, 10), top, start(i + 1), d′) |

where start(i) = (0 outs, bases empty) for i ≤ 9 and (0 outs, runner on 2nd) for i ≥ 10. The next state depends only on X_t and the PA outcome, so the process is a Markov chain by construction.

### 4.5 Estimating the kernel

The maximum-likelihood estimate of a Markov transition probability is the observed transition frequency:

$$\hat P(s \to s',\ r) = \frac{n(s \to s',\ r)}{\sum_{u,\,q} n(s \to u,\ q)}$$

where n counts training plate appearances that started in s, ended in s′, and scored r runs. The 2023–26 table uses 734,294 plate appearances and has 304 nonzero cells. PAs that ended a game before the third out (walk-offs, called games) are left out, because the play was cut short.

Example row, from 0 outs with the bases empty (2023–26, 178,662 plate appearances):

| Next state | Runs | Probability |
|---|---|---|
| 1 out, `___` | 0 | 68.3% |
| 0 out, `1__` | 0 | 23.3% |
| 0 out, `_2_` | 0 | 4.6% |
| 0 out, `___` (home run) | 1 | 3.3% |
| 0 out, `__3` | 0 | 0.4% |

Full tables: [transition_matrix_2023-26.csv](../results/baselines/transition_matrix_2023-26.csv) and [transitions_with_runs_2023-26.csv](../results/baselines/transitions_with_runs_2023-26.csv).

### 4.6 From transitions to win probability

P(home win | X_t = x) is the absorption probability W(x) of the full chain. It satisfies first-step analysis, W(x) = Σ_y P(x → y) W(y), with W = 1 at home win and 0 at away win. Rather than solve 38,880 equations at once, the code uses the structure of the chain: half-innings are independent given the score, so the problem splits into two layers.

**Layer 1: runs in the rest of a half-inning.** Let R_s(k) be the probability that exactly k more runs score before three outs, starting from s. Conditioning on the next PA:

$$R_s(k) = \sum_{s',\,r} P(s \to s',\ r)\, R_{s'}(k - r), \qquad R_{\mathrm{END}}(k) = \mathbf 1[k = 0]$$

This is solved by fixed-point iteration (k capped at 30 runs; the remaining probability is below 10⁻¹²). Run expectancy is RE(s) = Σ_k k·R_s(k).

**Layer 2: innings, backward.** Let W_top(i, d) and W_bot(i, d) be P(home win) at the start of the top or bottom of inning i with home ahead by d. With R^away and R^home the run distributions under each team's tilt:

$$W_{\mathrm{top}}(i, d) = \sum_k R^{\mathrm{away}}_{\mathrm{start}(i)}(k)\ W_{\mathrm{bot}}(i,\ d - k)$$

$$W_{\mathrm{bot}}(i, d) = \sum_k R^{\mathrm{home}}_{\mathrm{start}(i)}(k)\ W_{\mathrm{top}}(i + 1,\ d + k), \qquad i \le 8$$

For i ≥ 9 the bottom half ends the game: W_bot(i, d) = 1 if d > 0; otherwise home wins if it scores more than −d, and the game goes to extras if it scores exactly −d:

$$W_{\mathrm{bot}}(i, d) = \Pr(R^{\mathrm{home}} > -d) + \Pr(R^{\mathrm{home}} = -d)\cdot W_{\mathrm{tie}}, \qquad d \le 0$$

**Extra innings.** Every extra inning is the same, so if q_h = P(home outscores away in one extra inning) and q_0 = P(they score equally):

$$W_{\mathrm{tie}} = \frac{q_h}{1 - q_0}$$

**Mid-inning states.** From (i, h, s, d) the same formulas apply with R_s in place of R_start(i) for the current half-inning.

Worked example: bottom of the 9th, 1 out, runner on 2nd, home down 1, θ = 0. P(2 or more runs) = 0.164 and P(exactly 1 run) = 0.235, which sends the game to extras, won with probability 0.50. So W = 0.164 + 0.235 × 0.50 = **0.281**. A 200,000-game simulation gives the same value (section 8.1).

## 5. Pregame odds and the strength parameter θ

### 5.1 Why a strength parameter

The kernel is a league average, so without adjustment both teams are average and every game starts at exactly 50%. Real games have favorites: Kalshi's pregame prices for our games run from 38% (5th percentile) to 68% (95th percentile). The pregame price summarizes what the chain does not see: team quality, starting pitchers, injuries, and home-field advantage. θ carries that information into the chain with one number per game.

### 5.2 The pregame price

For each game the pregame price p₀ is the home-team midpoint of the **last 1-minute candle that ended before the first pitch and had both a bid and an ask**. The game is used only if that candle ended at most 60 seconds before the first pitch and its spread was at most 5¢. 189 games, all from 2025, fail this test and are dropped.

### 5.3 The tilt

For every transition, define its run value with RE from the untilted kernel (RE(END) = 0):

$$v(s \to s',\ r) = r + RE(s') - RE(s)$$

v measures how much a PA outcome helps the batting team. The tilted kernel for strength θ is

$$P_\theta(s \to s',\ r) = \frac{P(s \to s',\ r)\ e^{\theta\, v(s \to s',\, r)}}{Z_\theta(s)}, \qquad Z_\theta(s) = \sum_{u,\,q} P(s \to u,\ q)\ e^{\theta\, v(s \to u,\, q)}$$

The home team bats with P_{+θ}; the away team bats with P_{−θ}. θ > 0 makes good outcomes likelier when the home team bats and less likely when the away team bats, so it measures the net home advantage (hitting and pitching combined). θ < 0 favors the away team.

Example: the 0 out, `___` row for a game with θ = 0.129 (BAL at LAD, LAD at home, 71.5% pregame):

| Next state | Runs | Run value v | Untilted | LAD batting (θ = +0.129) | BAL batting (θ = −0.129) |
|---|---|---|---|---|---|
| 1 out, `___` | 0 | −0.231 | 0.683 | 0.663 | 0.703 |
| 0 out, `1__` | 0 | +0.394 | 0.233 | 0.245 | 0.222 |
| 0 out, `_2_` | 0 | +0.626 | 0.046 | 0.049 | 0.042 |
| 0 out, `___` (home run) | 1 | +1.000 | 0.033 | 0.038 | 0.029 |
| 0 out, `__3` | 0 | +0.869 | 0.004 | 0.005 | 0.004 |

### 5.4 Properties

1. θ = 0 gives back the estimated kernel.
2. Each tilted row sums to 1, and impossible transitions stay impossible (zero times e^(θv) is zero).
3. The tilt is an exponential family in θ, so the mean run value per PA under P_θ increases with θ: d/dθ E_θ[v] = Var_θ[v] ≥ 0. More run value for the home team and less for the away team raises P(home win) at first pitch. The code checks that this curve is strictly increasing on the grid before inverting it.
4. Among all kernels with the same mean run value per PA, P_θ is the one closest to P in Kullback–Leibler divergence. θ changes how often good and bad outcomes happen without inventing new kinds of outcomes.
5. The advantage shrinks as the game goes on. θ acts per PA, so it matters less when fewer PAs remain. A logit shift applied to the final probability would not have this property.

### 5.5 Fitting θ for each game

Let f(θ) be the chain's P(home win) at first pitch, W_θ(top 1, 0 out, `___`, d = 0). For each game:

1. Compute f on a grid θ ∈ [−0.6, 0.6] with step 0.005 (241 points). This range covers pregame prices of about 1–99%.
2. Solve f(θ̂) = p₀ by linear interpolation. f is strictly increasing, so θ̂ is unique.
3. Check that the chain with θ̂ reproduces p₀ within 0.001. Every game passes.
4. Hold θ̂ fixed for the whole game. Every in-game forecast is W_θ̂(X_t).

θ̂ is refitted for each training window, because f depends on the kernel. Code: `theta_grid` and `solve_theta` in [model.py](../src/mlb_kalshi/model.py); per-game values are in [results/evaluation/games.csv](../results/evaluation/games.csv).

**Consequence for the test.** The model and Kalshi agree at first pitch by design. The evaluation therefore tests how each one *updates* during the game from the same starting point. It is not a test of pregame forecasting.

### 5.6 Scale of θ

| θ | First-pitch P(home win) | Home runs per 9 innings | Away runs per 9 innings |
|---|---|---|---|
| 0 | 0.500 | 4.45 | 4.45 |
| +0.057 | 0.600 | 5.01 | 3.95 |
| +0.129 | 0.715 | 5.82 | 3.40 |
| −0.129 | 0.285 | 3.40 | 5.82 |

A 60% favorite corresponds to about 5.0 vs 4.0 runs per 9 innings. The Pythagorean rule of thumb, win share ≈ RS² / (RS² + RA²), gives 5.0² / (5.0² + 4.0²) = 0.61 for those run rates, close to the chain's 0.60.

Across the 4,291 evaluation games (2023–26 window), fitted θ has median +0.020, middle 50% from −0.014 to +0.052, middle 90% from −0.066 to +0.108, and range −0.168 to +0.188. The positive median reflects home-field advantage: the mean pregame price is 0.531, and home teams won 52.9% of these games.

### 5.7 Worked example

BAL at LAD, June 20, 2026. Kalshi had LAD at 71.5% before the game, which gives θ̂ = 0.129. BAL won.

| Moment | Score (LAD − BAL) | Chain, no θ | Chain, with θ | Kalshi |
|---|---|---|---|---|
| Top 1, 0 out, `___` | 0 | .500 | .715 | .715 |
| Top 3, 1 out, `___` | −1 | .407 | .603 | .625 |
| Bottom 5, 2 out, `1__` | −3 | .156 | .277 | .225 |
| Bottom 9, 2 out, `1_3` | −1 | .201 | .266 | .255 |

The whole game, plate appearance by plate appearance. The dashed line (no θ) starts at 50%, 21 points below Kalshi, and the gap narrows only as innings run out; the solid line (with θ) tracks Kalshi throughout.

![BAL at LAD, 2026-06-20](../results/timelines/2026-06-20_BAL_at_LAD_823937.png)

Data: [2026-06-20_BAL_at_LAD_823937.csv](../results/timelines/2026-06-20_BAL_at_LAD_823937.csv).

### 5.8 What θ does not do, and alternatives

- θ is fixed for the game. When the starting pitcher leaves, part of the pregame edge may leave with the starter; the chain cannot see that, and the market can.
- θ is one number for hitting and pitching together. Separate offense and defense parameters would need a second pregame input that Kalshi does not price.
- Alternatives we considered: (a) shift the final probability on the log-odds scale so it starts at p₀ (simpler, but the edge would not fade as the game shortens); (b) fit team-specific kernels (too little data per team per state). The logit shift is a useful baseline to add (section 12).

## 6. How predictions are made and scored

### 6.1 One forecast per plate appearance

Forecasts are made **at the first pitch of every plate appearance**. They are not on a minute or hour grid, and they are not averaged over a season. A typical game has about 76 PAs; about 46 per game pass the quote rules below and are scored (8 to 74 per game). Consecutive scored observations in a game are a median of 3.1 minutes apart in clock time (10th–90th percentile: 1.1 to 6.5 minutes), and the Kalshi quote used is a median of 19 seconds old at the first pitch ([timing table](../results/evaluation/EVALUATION.md#prediction-timing)).

At each scored PA we record two numbers for the same moment:

- **Model:** W_θ̂(X_t), the chain's P(home win) from the state at that first pitch.
- **Kalshi:** the home-team midpoint of the last 1-minute candle before that first pitch.

Each (game, PA) pair is one observation and contributes one squared error per forecast. Season and overall figures average these squared errors; nothing is aggregated before scoring. Every observation is in [predictions_by_pa.csv.gz](../results/evaluation/predictions_by_pa.csv.gz), one row per scored PA with the state, clock time, Kalshi quote, and forecasts.

The plot below shows one game. The grey line is Kalshi at every minute. The blue step line is the chain, which changes only when a new PA starts. Gold dots are the Kalshi quotes compared with the chain; hollow dots are PAs whose quote failed the rules and are not scored.

![BOS at SEA, 2025-06-16](../results/timelines/2025-06-16_BOS_at_SEA_777486.png)

Data for this plot: [2025-06-16_BOS_at_SEA_777486.csv](../results/timelines/2025-06-16_BOS_at_SEA_777486.csv). It runs offline from the snapshot in `data/` (`python -m scripts.game_timeline`).

### 6.2 Matching Kalshi quotes to plate appearances

Kalshi data come as 1-minute candles. For a PA whose first pitch is at time τ, we use the last candle that ended strictly before τ, and score the PA only if all three hold:

1. **Fresh:** the candle ended at most 60 seconds before τ.
2. **Same state:** the candle ended after the previous play's last state change, so the price could reflect the same outs, runners, and score the chain sees.
3. **Tight:** spread at most 5¢.

These rules come from the pilot audit ([ALIGNMENT_AUDIT.md](../results/pilot_alignment/ALIGNMENT_AUDIT.md)), which showed that a plain "nearest earlier candle" join often pairs a price with the wrong game state. Code: `align_pa` in [alignment.py](../src/mlb_kalshi/alignment.py).

### 6.3 Mean squared prediction error

Notation: games g = 1, …, G; scored PAs j = 1, …, n_g in game g; N = Σ_g n_g observations; Y_g = 1 if the home team won game g, else 0; p_gj is a forecast (model or Kalshi) at PA j of game g.

**MSPE (Brier score), every PA weighted equally.** This is the headline measure:

$$\mathrm{MSPE} = \frac{1}{N}\sum_{g=1}^{G}\sum_{j=1}^{n_g}\left(p_{gj} - Y_g\right)^2$$

**Game-weighted MSPE**, so games with many scored PAs do not count more:

$$\mathrm{MSPE}_{\mathrm{game}} = \frac{1}{G}\sum_{g=1}^{G}\ \frac{1}{n_g}\sum_{j=1}^{n_g}\left(p_{gj} - Y_g\right)^2$$

**Gap to Kalshi**, the quantity we test, with model forecasts m and Kalshi prices k:

$$\Delta = \mathrm{MSPE}_m - \mathrm{MSPE}_k$$

**Distance from Kalshi**, which needs no outcomes:

$$\mathrm{MSD} = \frac{1}{N}\sum_{g,\,j}\left(m_{gj} - k_{gj}\right)^2, \qquad \mathrm{RMSD} = \sqrt{\mathrm{MSD}}$$

The two are linked exactly by

$$\Delta = \mathrm{MSD} + \frac{2}{N}\sum_{g,\,j}\left(m_{gj} - k_{gj}\right)\left(k_{gj} - Y_g\right)$$

so the model can beat Kalshi only where its departures from the market point toward the actual result.

**Confidence interval for Δ.** PAs in the same game share Y_g, so they are not independent. We resample whole games: draw G games with replacement 1,000 times, recompute Δ on each draw as (sum over drawn games of each game's summed squared-error differences) / (sum of their n_g), and report the 2.5th and 97.5th percentiles.

Code: [src/mlb_kalshi/metrics.py](../src/mlb_kalshi/metrics.py) (`mspe`, `game_weighted_mspe`, `mean_squared_difference`, `bootstrap_gap`), used by [scripts/evaluate.py](../scripts/evaluate.py). The definitions and the identity are unit-tested in [tests/test_simulate.py](../tests/test_simulate.py). Per-game MSPE for Kalshi and the model is in [results/evaluation/games.csv](../results/evaluation/games.csv).

### 6.4 Other measures

- **Log loss:** (1/N) Σ −[Y log p + (1 − Y) log(1 − p)].
- **Calibration:** within each 10-point forecast bin, the mean forecast vs the share of home wins.
- **Price movement:** how closely the chain's changes from one scored PA to the next match Kalshi's.

### 6.5 Training and evaluation design

The kernel is trained on five windows: 2023, 2023–24, 2023–25, 2026, and 2023–26. Only **strictly earlier** windows support a real-time claim against the market: 2023–24 for 2025 games and 2023–25 for 2026 games. The `earlier_theta` rows in the results use exactly those, game by game.

The same-season windows include the evaluation games among about 180,000 training PAs per season. One game is about 0.04% of a season, and the kernel holds no information about who won. Section 7 shows that same-season and strictly-earlier windows score the same. Held-out games would become necessary if we tuned anything on evaluation outcomes, or added per-team, per-pitcher, or per-inning parameters. The validation in section 8 trains on 2023–24 only.

## 7. Results: Markov chain vs Kalshi

Full tables: [EVALUATION.md](../results/evaluation/EVALUATION.md). Every number below can be recomputed from [predictions_by_pa.csv.gz](../results/evaluation/predictions_by_pa.csv.gz).

### 7.1 Accuracy

Gap = MSPE(chain) − MSPE(Kalshi), with the 95% game-bootstrap interval in parentheses. A negative gap would mean the chain beat Kalshi.

| Evaluation games | Training seasons | Kalshi MSPE | Chain with θ: gap | Chain without θ: gap |
|---|---|---|---|---|
| 2025 (1,917 games, 82,405 PAs) | 2023–24, strictly earlier | 0.1583 | +0.0004 (−0.0002, +0.0010) | +0.0012 (−0.0006, +0.0032) |
| 2026 (2,374 games, 114,220 PAs) | 2023–25, strictly earlier | 0.1566 | +0.0003 (−0.0002, +0.0008) | +0.0024 (+0.0011, +0.0040) |
| All (4,291 games, 196,625 PAs) | strictly earlier, game by game | 0.1573 | +0.0003 (−0.0001, +0.0007) | +0.0019 (+0.0006, +0.0032) |
| All | 2023–26 | 0.1573 | +0.0003 (−0.0001, +0.0007) | +0.0019 (+0.0006, +0.0032) |

1. **With θ, the chain and Kalshi are statistically indistinguishable.** Kalshi is ahead by 0.0003, about 0.2% of the score, and the interval contains zero. The game-weighted MSPE tells the same story (0.1547 vs 0.1544), and so does log loss (0.4704 vs 0.4694).
2. **Without θ, the chain is clearly worse over all games.** The pregame price carries information that the game state alone does not. Without θ the chain sits 5.7¢ (root mean square) from Kalshi; with θ, 2.3¢.
3. **Training window does not matter.** Strictly-earlier training scores the same as training that includes the evaluation season, to four decimals. Runs per 9 innings by season are 4.58, 4.35, 4.41, and 4.44 (2023–26).
4. **The gap is stable through the game.** It is +0.0002 in innings 1–3, +0.0005 in innings 4–6, +0.0004 in innings 7–9, and −0.0031 (−0.0066, +0.0006) in extra innings, which have only 1,580 observations.

### 7.2 Price movement (2023–26 window with θ, against Kalshi at the same plate appearance)

| Measure | Value |
|---|---|
| Mean / median absolute gap | 1.6¢ / 1.1¢ |
| Share within 2¢ / 5¢ | 71% / 96% |
| Correlation of changes between consecutive scored PAs | 0.971 |
| Slope of Kalshi change on chain change | 0.98 |
| Same direction when the chain moves at least 5¢ (48,953 cases) | 99.3% |

### 7.3 Calibration

Both forecasts are close to the diagonal. The one consistent lean is in the 10–40% and 60–70% bins, where both overstate the home team: the chain by 2.1–2.3 points, Kalshi by 0.0–1.5 points. Bins at or above 70%, and the 40–60% range, are within about 1 point for both. Table: [EVALUATION.md](../results/evaluation/EVALUATION.md#calibration-all-seasons).

Kalshi's bin counts differ by up to 1% from the November 23 table. Prices are now rounded to remove floating-point noise, so a quote of exactly 0.30 that was stored as 0.29999… now falls in the 0.3–0.4 bin where it belongs. MSPE and every other figure are unchanged.

## 8. Simulation results and validation on held-out games

Full tables: [SIMULATION.md](../results/simulation/SIMULATION.md). Code: [simulate.py](../src/mlb_kalshi/simulate.py) (Monte Carlo), [path_stats.py](../src/mlb_kalshi/path_stats.py) (exact and observed path statistics), [scripts/simulate.py](../scripts/simulate.py).

### 8.1 Simulation confirms the win-probability calculation

The simulator plays games forward one plate appearance at a time, drawing each transition from the same kernel and applying the same game rules. For 10 situations (including every row of the worked example in section 5.7), 200,000 simulated games each:

| Situation | θ | Exact | Simulated | z |
|---|---|---|---|---|
| First pitch, even teams | 0 | 0.5000 | 0.5005 | +0.4 |
| First pitch, 60% home favorite | +0.057 | 0.5999 | 0.5981 | −1.7 |
| Top 3, 1 out, `___`, home down 1 | +0.129 | 0.6031 | 0.6008 | −2.0 |
| Bottom 9, 1 out, `_2_`, home down 1 | 0 | 0.2814 | 0.2819 | +0.5 |
| Top 10, 0 out, `_2_`, tied | 0 | 0.5000 | 0.5010 | +0.9 |

Largest |z| over all 10 is 2.01, which is within what chance produces across 10 comparisons. The exact recursion of section 4.6 computes what it claims to.

### 8.2 Validation design

The kernel is fitted on **2023–24 only** (367,008 PAs) and compared with **2025–26** (367,715 PAs in 4,859 games), which it never saw.

The kernel reproduces one-step frequencies by construction, so one-step checks prove little. The statistics below span many plate appearances: whether a runner ever reaches third base in a half-inning, how many PAs it lasts, how many runs follow a given state, how close the final margin is. If the Markov assumption of section 4.3 holds, the chain's exact values, its simulated values, and the held-out observations should agree. Each statistic is computed three ways:

- **Exact:** absorbing-chain formulas. The fundamental matrix N = (I − Q)⁻¹ gives expected PAs and expected PAs in each state; hitting probabilities give the chance of ever reaching a set of states (for example, any state with a runner on 3rd); the run distribution R_s gives runs.
- **Simulated:** 1,000,000 simulated half-innings, or 214,550 simulated games.
- **Observed:** the held-out games, with standard errors.

### 8.3 Half-innings: the chain matches

Innings 1–8 and the top of the 9th, starting with 0 outs and the bases empty: 82,571 held-out half-innings.

| Statistic (per half-inning) | Exact (chain) | Simulated | Observed (± s.e.) | z |
|---|---|---|---|---|
| Runs scored | 0.496 | 0.496 | 0.498 ± 0.004 | +0.5 |
| P(0 runs) | 0.727 | 0.727 | 0.729 ± 0.002 | +1.3 |
| P(4 or more runs) | 0.024 | 0.024 | 0.025 ± 0.001 | +2.1 |
| Plate appearances | 4.257 | 4.259 | 4.265 ± 0.005 | +1.7 |
| **P(a runner reaches 3rd base)** | **0.218** | **0.219** | **0.218 ± 0.001** | **+0.3** |
| PAs that start with a runner on 3rd | 0.395 | 0.396 | 0.395 ± 0.003 | −0.0 |
| P(a runner reaches 2nd or 3rd) | 0.397 | 0.397 | 0.397 ± 0.002 | +0.1 |
| P(a runner on 3rd with fewer than 2 outs) | 0.127 | 0.128 | 0.127 ± 0.001 | −0.4 |

A runner reaches third base in 21.8% of half-innings, in the chain and in the held-out games alike. For an average half-inning, the 24-state chain reproduces the multi-step behavior of real baseball.

### 8.4 Where the chain is wrong

**Runs after the first batters reach.** From 0 outs with runners on 1st and 2nd, held-out teams scored 1.582 more runs on average; the chain expects 1.482 (z = +4.1). With the bases loaded and 0 outs: 2.495 vs 2.269 (z = +4.4). With a runner on 2nd and 0 outs: 1.176 vs 1.117 (z = +2.9). The other 21 states are within 2.2 standard errors ([table](../results/simulation/SIMULATION.md#c-runs-from-each-baseout-state-to-the-end-of-the-half-inning)). A half-inning reaches these states more often when the pitcher is struggling or the lineup is strong, and both conditions persist for the next batters. A single pooled kernel has no memory of how the state was reached, so it underestimates what comes next. The game is a mixture of chains with different strengths, and the mixture is not itself Markov in (outs, runners).

**Runs by inning.** The chain gives every inning 0.496 expected runs. Held out: 0.531 in the 1st (z = +3.3), 0.453 in the 2nd (z = −4.4), 0.520 in the 5th (z = +2.2), and within 2 standard errors elsewhere. The 1st inning always starts with the top of the batting order, so the 2nd inning more often starts with the weakest hitters. The 5th is when lineups face a tiring starter for the third time. These effects largely cancel over a full game.

**Extra innings.** In 586 held-out tops of extra innings (starting with a runner on 2nd), a runner reached 3rd in 70.5% vs the chain's 64.6% (z = +3.1), and 1.44 PAs per half-inning started with a runner on 3rd vs 1.21 (z = +3.9). Scoring exactly one run was *less* common than the chain expects (28.8% vs 32.7%), and scoring none more common (43.7% vs 39.7%); mean runs agree (1.12 vs 1.12). This fits teams moving the automatic runner to 3rd at the cost of an out, a strategy that regulation innings do not show. The data do not label bunts, so this is an interpretation. It is the clearest example in our data of a situation-dependent regime of the kind sections 9 and 10 model.

**Whole games.** Each of the 4,291 evaluation games was simulated 50 times with its own θ and compared with the actual results of the same games:

| Statistic | Simulated | Observed | z |
|---|---|---|---|
| P(home team wins) | 0.532 | 0.529 | −0.4 |
| Runs per game, both teams | 9.01 | 8.98 | −0.4 |
| P(extra innings) | 0.099 | 0.085 | −3.2 |
| P(walk-off win) | 0.101 | 0.086 | −3.6 |
| P(one-run game) | 0.300 | 0.284 | −2.3 |
| P(final margin of 5 or more) | 0.257 | 0.287 | +4.3 |

Win rate and scoring level match. The spread of outcomes does not: the chain produces too many close games and too few blowouts. This is the game-level face of the state-level finding above: real big innings are bigger and more clustered than a single kernel allows, and θ, fixed for the game, cannot represent a starter who is having a bad day.

### 8.5 What the validation means for the forecasts

The chain is right on average, which is why its MSPE ties Kalshi's. Its errors sit in particular situations: early-inning lineup effects, innings that are already going badly for the pitcher, extra innings, and the frequency of blowouts. In each, the market has information the chain does not (who is pitching, how well, who is due up). Kalshi's small edge in innings 4–9 (section 7.1, not statistically significant) is consistent with that. These are the situations the next models should target: a situation-dependent kernel (tested in section 9) and the regime model (section 10).

## 9. Situational matrices and a fading θ

Full tables: [SITUATIONAL.md](../results/situational/SITUATIONAL.md). Code: [situational.py](../src/mlb_kalshi/situational.py), [scripts/situational.py](../scripts/situational.py).

Section 8 found that the single matrix misses in specific situations. This section tests the two changes we proposed in the November email. Each can be switched off, and then it gives exactly the original model: on all 196,625 evaluation forecasts the difference is at most 5 × 10⁻⁷.

### 9.1 The two changes

**Situational matrices.** Each half-inning uses one of 9 matrices: the inning group (1–3, 4–6, 7+, with extra innings counted as 7+) crossed with the batting team's lead *when the half-inning began* (behind, tied, ahead).

- **Why the start of the half-inning.** Grouping by the score at each plate appearance gives a misleading picture. Early in a game a team is usually ahead only because it just scored, so the plate appearances in the middle of a rally land in the "ahead" group. That group then averages 0.156 runs per plate appearance in innings 1–3. Grouped by the score at the start of the half-inning, the same group averages 0.127.
- **Shrinkage.** Some groups see a state only a few dozen times. Each row is shrunk toward the league-wide matrix P:

  $$P_g(s \to s',\ r) = \frac{C_g(s \to s',\ r) + \alpha\, P(s \to s',\ r)}{n_g(s) + \alpha}$$

  Here C_g counts group g's transitions and n_g(s) its plate appearances from state s. A row seen 20,000 times keeps its own frequencies; a row seen 50 times stays close to the league average. α = 3,000 was chosen by fitting on 2023 and scoring 2024, before looking at 2025–26.
- **θ.** The tilt of section 5.3 is applied to whichever matrix is in use, with the league-wide run values.

**Fading θ.** Inning i uses θ_i = θ₀ · w_i, and every extra inning uses w₁₀. θ₀ is re-solved for each game, so the first-pitch probability still equals Kalshi's price. Two shapes were tried:

- **Exponential:** w_i = ρ^(i−1) for ρ from 0.95 to 0.6. ρ = 0.8 keeps 17% of θ by the 9th inning.
- **Step:** full θ through the 5th inning, then λθ for λ from 0.75 to 0, because starters usually leave around then.

Section 5.4 already noted that θ's effect shrinks on its own as fewer plate appearances remain. A fading θ adds an extra fade on top of that.

### 9.2 The matrices do differ, late in the game

Runs per half-inning, all four seasons (starting with 0 outs and the bases empty; bottom of the 9th left out because it stops at a walk-off):

| Innings | Behind | Tied | Ahead | Ahead − behind |
|---|---|---|---|---|
| 1–3 | 0.496 | 0.488 | 0.546 | +0.050 (z = +3.6) |
| 4–6 | 0.493 | 0.500 | 0.538 | +0.045 (z = +4.7) |
| 7–9 | **0.439** | 0.495 | **0.541** | **+0.102 (z = +10.2)** |

- **It is not team quality.** A trailing team is more often the weaker team, and θ already accounts for that. But in games Kalshi priced as even (pregame 45–55%), the late gap is the same: +0.116 ± 0.024 runs, against +0.117 ± 0.015 in all games. A likely cause is bullpen use: a team protecting a lead brings in its best relievers, so the trailing team faces them.
- **Held-out plate appearances.** Fitted on 2023–24, the situational matrices give the plate-appearance outcomes of 2025–26 slightly more probability than the league-wide matrix does: +0.05% on average (95% interval +0.04% to +0.06%).
  - The whole gain is in innings 7+: +0.15% when behind, +0.40% when tied (this group includes extra innings), and +0.06% when ahead.
  - In innings 1–6 the 9 matrices are no better than one, and every interval contains zero.

### 9.3 Forecasts: no measurable gain

Trained on strictly earlier seasons, as in section 7. The fading amount was chosen on 2025 games and then tested on 2026 games. MSPE changes are relative to the original model; negative is better.

| Model | 2025 change (used to choose) | 2026 change (test) | All games: change | All games: gap vs Kalshi |
|---|---|---|---|---|
| Original (league-wide, no fading) | — | — | — | +0.0003 (−0.0001, +0.0007) |
| Situational, no fading | −0.0002 | −0.0001 (−0.0002, +0.0001) | −0.0001 (−0.0002, +0.0000) | +0.0002 (−0.0002, +0.0006) |
| League-wide, exponential ρ = 0.7 | −0.0006 | +0.0003 (−0.0003, +0.0011) | −0.0001 (−0.0007, +0.0006) | +0.0003 (−0.0003, +0.0009) |
| League-wide, step λ = 0.25 | −0.0005 | +0.0001 (−0.0003, +0.0006) | −0.0002 (−0.0006, +0.0002) | +0.0002 (−0.0003, +0.0006) |
| Situational, step λ = 0.25 | −0.0007 | +0.0001 (−0.0004, +0.0007) | −0.0002 (−0.0007, +0.0002) | +0.0001 (−0.0003, +0.0006) |

1. **Situational matrices help slightly in every inning group, but too little to measure.** The change is −0.0001 and its interval touches zero. The late-game effect of section 9.2 is real, but it changes the forecasts too little to separate from noise in 4,291 games.
2. **Fading θ does not hold up.** In 2025 strong fading looked better. In 2026, the held-out test, the same setting is slightly worse, mostly in innings 7–9 (+0.0008 for ρ = 0.7). Mild fading (ρ = 0.95 or λ = 0.75) is indistinguishable from none. The two seasons disagree, so the 2025 gain looks like noise. The chain's built-in fade from section 5.4 already matches how the market discounts the pregame edge.
3. **The tie with Kalshi does not change.** Every model stays within 0.0003 of Kalshi, with intervals that contain zero.

### 9.4 Whole games: the situational matrices fix the margin misses

Matrices fitted on 2023–24. Each of the 4,287 complete evaluation games is simulated 25 times with its own θ₀ and compared with the actual games. z = (observed − simulated) / standard error.

| Statistic | Observed | Original: simulated (z) | Situational: simulated (z) | Situational, exponential ρ = 0.7 (z) |
|---|---|---|---|---|
| P(home team wins) | 0.529 | 0.531 (−0.3) | 0.532 (−0.4) | 0.533 (−0.5) |
| P(extra innings) | 0.085 | 0.098 (−3.0) | 0.093 (−1.9) | 0.094 (−2.1) |
| P(walk-off win) | 0.086 | 0.101 (−3.5) | 0.095 (−2.2) | 0.091 (−1.3) |
| P(one-run game) | 0.284 | 0.303 (−2.8) | **0.287 (−0.4)** | 0.283 (+0.1) |
| P(margin of 5 or more) | 0.287 | 0.255 (+4.5) | **0.273 (+1.9)** | 0.277 (+1.4) |
| Runs per game, both teams | 8.98 | 8.99 (−0.1) | 8.99 (−0.1) | 9.06 (−1.1) |

The original chain makes games too close. With situational matrices, a team that falls behind late scores less and a team that leads keeps scoring, so leads tend to grow. Blowouts become more common and one-run games and extra innings less common, which matches the real games. The one-run gap almost disappears (z from −2.8 to −0.4), and the blowout gap shrinks by more than half.

### 9.5 What this means

- **For the model:** the situational matrices are the better description of baseball. They pass the whole-game checks the single matrix fails. For forecasting, though, they're a wash: a 0.0001 improvement that isn't significant.
- **For θ:** a fixed θ is enough. We found no evidence that the pregame edge fades faster than the chain already lets it.
- **For the market comparison:** the remaining ~0.0003 gap to Kalshi is not explained by inning or score situation. It more likely comes from what neither version sees: who is pitching and how well, and who is due up (section 8.4).
- **For the HMM (section 10):** the observed late-game regimes already capture the behind/ahead difference. A hidden regime would need to explain something more, such as the big innings of section 8.4, which these matrices do not fix.

## 10. Planned extension: two-regime hidden Markov model

Status: proposed, not implemented. The single kernel in section 4 treats every half-inning alike. Teams change approach: a team trailing late may steal, bunt, and send runners more often, and a team protecting a lead may play for single runs. The proposal lets the kernel switch between two regimes that we do not observe directly.

**Regimes.** For the team batting in half-inning ℓ of a game, a hidden regime Z_ℓ ∈ {A, C}: A = aggressive, C = conservative.

**Regime dynamics.** Each team's regime follows its own two-state Markov chain from one of its half-innings to the next:

$$\Pr(Z_{\ell+1} = z' \mid Z_\ell = z) = \Gamma(z, z'), \qquad \Pr(Z_1 = z) = \pi(z)$$

**Observations given the regime.** Within a half-inning in regime z, plate appearances follow a regime-specific kernel P^(z)(s → s′, r), with the θ tilt applied on top as in section 5. A half-inning's observed path (s₀, r₁, s₁, …, END) has likelihood

$$L_\ell(z) = \prod_{t} P^{(z)}(s_{t-1} \to s_t,\ r_t)$$

**Estimation.** Baum–Welch (expectation–maximization) on each team-game's sequence of half-innings. The forward–backward pass gives each half-inning's posterior regime probabilities. The M-step re-estimates P^(A) and P^(C) from posterior-weighted transition counts, and Γ from posterior-weighted regime changes. Labels are fixed by naming A the regime with more runner advancement and more outs on the bases. Size: two 24-state kernels (about 600 nonzero cells) plus 4 regime parameters, against about 367,000 PAs per season.

**Forecasting.** The forward filter gives α_t(z_h, z_a) = Pr(home regime z_h, away regime z_a | everything observed so far in the game). The win-probability recursion of section 4.6 extends to the product state (game state, home regime, away regime), four times larger, and the forecast is

$$\Pr(\text{home win} \mid \text{history}) = \sum_{z_h,\,z_a} \alpha_t(z_h, z_a)\ W(X_t,\ z_h,\ z_a)$$

**Tests.** (1) Held-out log-likelihood vs the single kernel, with BIC for the extra parameters; (2) MSPE gap to Kalshi, overall and in innings 7–9; (3) the path statistics of section 8, especially those the single chain misses.

A simpler step comes first: an *observed* regime defined by the situation (innings 7 and later with the score within 2 runs, vs everything else). If that captures most of the difference, the hidden version may not be needed.

## 11. Limitations

- **One kernel for every situation.** The main chain ignores players, pitching changes, and late-game strategy such as closers, bunts, and intentional walks. θ is fixed for the whole game. Section 8 measures where this shows; section 9 tests situational matrices and a fading θ.
- **Data coverage.** Regular-season games only. Walk-off plate appearances are excluded from the kernel counts.
- **Price data.** Kalshi prices are 1-minute candle midpoints, not tick data or executable prices. Nothing here is a trading result.
- **Same-season windows** see that season's scoring level. Strictly-earlier windows give the same results.

## 12. Next steps

1. **Two-regime HMM** (section 10). The observed regimes of section 9 already capture the late behind/ahead difference, so a hidden regime would have to add something beyond them, such as a pitcher struggling within an inning (the big-inning miss of section 8.4, which section 9 does not fix).
2. **Logit-shift baseline** for θ (section 5.8).
3. **Direct check of win probabilities** against observed win rates in full states with enough data.

Done since the November review: the situation-dependent kernel and the fading θ (section 9).

## 13. Reproduce

See the [README](../README.md#reproduce-the-results). On a laptop, collecting both batches took about 2½ hours, the evaluation about 1¾ hours (it fits θ for every game under five training windows), and the simulation about 12 minutes. The BOS at SEA timeline and part A of the simulation run offline from committed files.

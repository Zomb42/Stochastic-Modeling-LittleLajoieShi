# Simulation results

Every number here comes from `python -m scripts.simulate` (see the docstring for the full command). Random seed 2026.

## A. Exact recursion vs simulation (2023-26 matrix)

Each row simulates 200,000 games forward from the situation, one plate appearance at a time, and compares the home win rate with the exact recursion. z = (simulated − exact) / standard error. |z| below 2 is what chance alone produces about 95% of the time.

| Situation | θ | Exact | Simulated | Std. error | z |
|---|---|---|---|---|---|
| First pitch, even teams | +0.000 | 0.5000 | 0.5005 | 0.0011 | +0.42 |
| First pitch, 60% favorite at home | +0.057 | 0.5999 | 0.5981 | 0.0011 | -1.70 |
| First pitch, BAL at LAD example (71.5%) | +0.129 | 0.7149 | 0.7144 | 0.0010 | -0.51 |
| First pitch, away team favored | -0.200 | 0.1903 | 0.1907 | 0.0009 | +0.43 |
| Top 3, 1 out, empty, home down 1 (BAL at LAD) | +0.129 | 0.6031 | 0.6008 | 0.0011 | -2.01 |
| Bottom 5, 2 out, runner on 1st, home down 3 (BAL at LAD) | +0.129 | 0.2766 | 0.2776 | 0.0010 | +1.07 |
| Top 7, 0 out, empty, tied | +0.057 | 0.5636 | 0.5634 | 0.0011 | -0.20 |
| Bottom 9, 1 out, runner on 2nd, home down 1 | +0.000 | 0.2814 | 0.2819 | 0.0010 | +0.46 |
| Bottom 9, 2 out, runners on 1st and 3rd, home down 1 (BAL at LAD) | +0.129 | 0.2655 | 0.2650 | 0.0010 | -0.52 |
| Top 10, 0 out, runner on 2nd, tied | +0.000 | 0.5000 | 0.5010 | 0.0011 | +0.86 |

Largest |z|: 2.01. No difference reaches 3 standard errors, so the recursion and the simulation agree. With 10 comparisons, one |z| near 2 is what chance alone produces.

## Training and held-out data

- **Training:** 367,008 plate appearances from 2023–2024.
- **Held out:** 367,715 plate appearances in 4,859 games from 2025–2026, never used to fit anything.

The matrix matches one-step frequencies by construction. The statistics below span many plate appearances, so they test whether the Markov assumption holds over whole half-innings and games. Observed values show ± one standard error. z = (observed − exact) / standard error.

## B1. Half-innings: innings 1–8 and the top of the 9th, starting with 0 outs and the bases empty

Simulated: 1,000,000 half-innings.

| Statistic | Exact (chain) | Simulated | Observed, held out (n = 82,571) | Obs − exact | z |
|---|---|---|---|---|---|
| Runs scored | 0.496 | 0.496 | 0.498 ± 0.004 | +0.002 | +0.5 |
| P(0 runs) | 0.727 | 0.727 | 0.729 ± 0.002 | +0.002 | +1.3 |
| P(exactly 1 run) | 0.147 | 0.147 | 0.145 ± 0.001 | -0.001 | -1.1 |
| P(exactly 2 runs) | 0.070 | 0.070 | 0.068 ± 0.001 | -0.002 | -1.8 |
| P(exactly 3 runs) | 0.032 | 0.032 | 0.032 ± 0.001 | -0.000 | -0.4 |
| P(4 or more runs) | 0.024 | 0.024 | 0.025 ± 0.001 | +0.001 | +2.1 |
| Plate appearances | 4.257 | 4.259 | 4.265 ± 0.005 | +0.008 | +1.7 |
| P(a runner reaches 3rd base) | 0.218 | 0.219 | 0.218 ± 0.001 | +0.000 | +0.3 |
| Plate appearances that start with a runner on 3rd | 0.395 | 0.396 | 0.395 ± 0.003 | -0.000 | -0.0 |
| P(a runner reaches 2nd or 3rd) | 0.397 | 0.397 | 0.397 ± 0.002 | +0.000 | +0.1 |
| P(a runner on 3rd with fewer than 2 outs) | 0.127 | 0.128 | 0.127 ± 0.001 | -0.001 | -0.4 |

## B2. Half-innings: tops of extra innings, starting with 0 outs and a runner on 2nd

Simulated: 250,000 half-innings.

| Statistic | Exact (chain) | Simulated | Observed, held out (n = 586) | Obs − exact | z |
|---|---|---|---|---|---|
| Runs scored | 1.117 | 1.111 | 1.121 ± 0.060 | +0.004 | +0.1 |
| P(0 runs) | 0.397 | 0.398 | 0.437 ± 0.021 | +0.040 | +2.0 |
| P(exactly 1 run) | 0.327 | 0.326 | 0.288 ± 0.019 | -0.038 | -2.0 |
| P(exactly 2 runs) | 0.143 | 0.144 | 0.128 ± 0.014 | -0.015 | -1.1 |
| P(exactly 3 runs) | 0.073 | 0.073 | 0.077 ± 0.011 | +0.004 | +0.3 |
| P(4 or more runs) | 0.060 | 0.059 | 0.070 ± 0.011 | +0.010 | +0.9 |
| Plate appearances | 4.315 | 4.313 | 4.418 ± 0.065 | +0.103 | +1.6 |
| P(a runner reaches 3rd base) | 0.646 | 0.647 | 0.705 ± 0.019 | +0.059 | +3.1 |
| Plate appearances that start with a runner on 3rd | 1.207 | 1.210 | 1.440 ± 0.059 | +0.233 | +3.9 |
| P(a runner reaches 2nd or 3rd) | 1.000 | 1.000 | 1.000 ± 0.000 | +0.000 | — |
| P(a runner on 3rd with fewer than 2 outs) | 0.490 | 0.492 | 0.522 ± 0.021 | +0.032 | +1.5 |

## C. Runs from each base/out state to the end of the half-inning

Innings 1–8 and the top of the 9th, complete half-innings only.

| State at the start of a plate appearance | PAs held out | Expected runs, chain | Observed | z | P(≥1 run), chain | Observed |
|---|---|---|---|---|---|---|
| 0 out, ___ | 86,538 | 0.496 | 0.500 | +1.2 | 0.273 | 0.271 |
| 0 out, 1__ | 20,695 | 0.891 | 0.893 | +0.3 | 0.419 | 0.414 |
| 0 out, _2_ | 4,479 | 1.117 | 1.176 | +2.9 | 0.603 | 0.616 |
| 0 out, 12_ | 5,123 | 1.482 | 1.582 | +4.1 | 0.617 | 0.630 |
| 0 out, __3 | 505 | 1.378 | 1.354 | -0.4 | 0.833 | 0.816 |
| 0 out, 1_3 | 1,681 | 1.802 | 1.819 | +0.4 | 0.854 | 0.852 |
| 0 out, _23 | 1,009 | 1.959 | 2.010 | +1.1 | 0.849 | 0.851 |
| 0 out, 123 | 1,437 | 2.269 | 2.495 | +4.4 | 0.856 | 0.873 |
| 1 out, ___ | 62,821 | 0.265 | 0.267 | +0.6 | 0.162 | 0.161 |
| 1 out, 1__ | 25,565 | 0.531 | 0.527 | -0.6 | 0.270 | 0.266 |
| 1 out, _2_ | 7,970 | 0.680 | 0.673 | -0.5 | 0.403 | 0.399 |
| 1 out, 12_ | 8,959 | 0.926 | 0.941 | +1.1 | 0.415 | 0.421 |
| 1 out, __3 | 2,309 | 0.943 | 0.920 | -1.1 | 0.646 | 0.655 |
| 1 out, 1_3 | 3,811 | 1.179 | 1.201 | +1.0 | 0.642 | 0.649 |
| 1 out, _23 | 2,504 | 1.401 | 1.391 | -0.4 | 0.690 | 0.678 |
| 1 out, 123 | 3,083 | 1.572 | 1.637 | +2.2 | 0.667 | 0.687 |
| 2 out, ___ | 49,788 | 0.101 | 0.105 | +1.7 | 0.069 | 0.070 |
| 2 out, 1__ | 26,232 | 0.232 | 0.232 | +0.1 | 0.129 | 0.126 |
| 2 out, _2_ | 10,590 | 0.331 | 0.325 | -0.7 | 0.221 | 0.218 |
| 2 out, 12_ | 10,837 | 0.457 | 0.459 | +0.2 | 0.230 | 0.229 |
| 2 out, __3 | 4,260 | 0.352 | 0.362 | +0.8 | 0.247 | 0.260 |
| 2 out, 1_3 | 5,541 | 0.519 | 0.502 | -1.3 | 0.280 | 0.265 |
| 2 out, _23 | 2,641 | 0.592 | 0.575 | -0.8 | 0.268 | 0.259 |
| 2 out, 123 | 3,812 | 0.793 | 0.762 | -1.4 | 0.331 | 0.321 |

## D. Runs per half-inning, by inning

The chain treats every inning alike. Real lineups do not: the 1st inning always starts with the top of the batting order.

| Inning | Half-innings | Observed runs | Chain | Obs − chain | z |
|---|---|---|---|---|---|
| 1 | 9,718 | 0.531 | 0.496 | +0.035 | +3.3 |
| 2 | 9,718 | 0.453 | 0.496 | -0.043 | -4.4 |
| 3 | 9,718 | 0.503 | 0.496 | +0.007 | +0.7 |
| 4 | 9,718 | 0.495 | 0.496 | -0.001 | -0.1 |
| 5 | 9,718 | 0.520 | 0.496 | +0.023 | +2.2 |
| 6 | 9,714 | 0.506 | 0.496 | +0.010 | +0.9 |
| 7 | 9,709 | 0.484 | 0.496 | -0.012 | -1.1 |
| 8 | 9,706 | 0.503 | 0.496 | +0.007 | +0.6 |
| 9 (top only) | 4,852 | 0.471 | 0.496 | -0.025 | -1.7 |

## E. Whole games, each simulated with its own pregame θ

θ for these 4,291 games: median +0.020, middle 90% -0.066 to +0.108.

Games simulated: 214,550 (50 per evaluation game, each with its own θ). Observed: 4,287 of the same games that went at least 9 innings.

| Statistic | Simulated | Observed | Obs − sim | z |
|---|---|---|---|---|
| P(home team wins) | 0.532 | 0.529 | -0.003 | -0.4 |
| P(extra innings) | 0.099 | 0.085 | -0.014 | -3.2 |
| P(walk-off win) | 0.101 | 0.086 | -0.016 | -3.6 |
| P(one-run game) | 0.300 | 0.284 | -0.016 | -2.3 |
| P(margin of 5 or more) | 0.257 | 0.287 | +0.030 | +4.3 |
| Runs per game, home team | 4.535 | 4.512 | -0.023 | -0.5 |
| Runs per game, away team | 4.473 | 4.468 | -0.006 | -0.1 |
| Runs per game, both teams | 9.008 | 8.979 | -0.029 | -0.4 |

| Final margin (home − away) | Simulated | Observed |
|---|---|---|
| −5 or less | 0.129 | 0.147 |
| −4 to −3 | 0.129 | 0.123 |
| −2 | 0.093 | 0.091 |
| −1 | 0.118 | 0.109 |
| +1 | 0.183 | 0.174 |
| +2 | 0.095 | 0.089 |
| +3 to +4 | 0.126 | 0.126 |
| +5 or more | 0.128 | 0.140 |


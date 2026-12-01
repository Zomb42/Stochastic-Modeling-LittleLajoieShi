# Evaluation: Markov chain vs Kalshi

One observation = one plate appearance, scored just before its first pitch. For forecast p and outcome Y (1 = home win), with N observations over G games:

- **MSPE (Brier)** = (1/N) Σ_g Σ_j (p_gj − Y_g)², every plate appearance weighted equally.
- **MSPE, game-weighted** = (1/G) Σ_g [(1/n_g) Σ_j (p_gj − Y_g)²], every game weighted equally.
- **RMS diff vs Kalshi** = √[(1/N) Σ_g Σ_j (p_gj − k_gj)²], the typical distance from Kalshi's price k, in cents.
- **Gap** = MSPE(forecast) − MSPE(Kalshi). The 95% interval resamples whole games (1,000 draws).

Code: `src/mlb_kalshi/metrics.py`. **Earlier** marks windows trained only on seasons before the evaluation season. `earlier_*` uses, game by game, the largest such window (2023-24 for 2025 games, 2023-25 for 2026 games).

## Prediction timing

| Measure | Value |
|---|---|
| Games / observations | 4,291 / 196,625 |
| Observations per game: mean (median; min–max) | 45.8 (46; 8–74) |
| Clock time between consecutive observations in a game: median (10th–90th percentile) | 3.1 min (1.1–6.5 min) |
| Age of the Kalshi quote at the first pitch: median | 19 s |

## Evaluation season 2025: 1,917 games, 82,405 observations

| Forecast | Earlier | MSPE (Brier) | MSPE, game-weighted | Log loss | RMS diff vs Kalshi | Gap vs Kalshi (95% CI) |
|---|---|---|---|---|---|---|
| kalshi |  | 0.1583 | 0.1550 | 0.4726 |  |  |
| earlier_base | yes | 0.1595 | 0.1570 | 0.4748 | 6.1¢ | +0.0012 (-0.0006, +0.0032) |
| earlier_theta | yes | 0.1586 | 0.1553 | 0.4739 | 2.3¢ | +0.0004 (-0.0002, +0.0010) |
| 2023_base | yes | 0.1596 | 0.1570 | 0.4750 | 6.2¢ | +0.0013 (-0.0006, +0.0032) |
| 2023_theta | yes | 0.1587 | 0.1554 | 0.4741 | 2.4¢ | +0.0004 (-0.0002, +0.0011) |
| 2023-24_base | yes | 0.1595 | 0.1570 | 0.4748 | 6.1¢ | +0.0012 (-0.0006, +0.0032) |
| 2023-24_theta | yes | 0.1586 | 0.1553 | 0.4739 | 2.3¢ | +0.0004 (-0.0002, +0.0010) |
| 2023-25_base | no | 0.1595 | 0.1570 | 0.4747 | 6.1¢ | +0.0012 (-0.0006, +0.0032) |
| 2023-25_theta | no | 0.1586 | 0.1553 | 0.4739 | 2.3¢ | +0.0004 (-0.0003, +0.0010) |
| 2026_base | no | 0.1595 | 0.1570 | 0.4748 | 6.1¢ | +0.0012 (-0.0006, +0.0032) |
| 2026_theta | no | 0.1586 | 0.1553 | 0.4739 | 2.3¢ | +0.0004 (-0.0003, +0.0010) |
| 2023-26_base | no | 0.1595 | 0.1570 | 0.4747 | 6.1¢ | +0.0012 (-0.0006, +0.0032) |
| 2023-26_theta | no | 0.1586 | 0.1553 | 0.4739 | 2.3¢ | +0.0004 (-0.0003, +0.0010) |

## Evaluation season 2026: 2,374 games, 114,220 observations

| Forecast | Earlier | MSPE (Brier) | MSPE, game-weighted | Log loss | RMS diff vs Kalshi | Gap vs Kalshi (95% CI) |
|---|---|---|---|---|---|---|
| kalshi |  | 0.1566 | 0.1540 | 0.4671 |  |  |
| earlier_base | yes | 0.1590 | 0.1567 | 0.4733 | 5.4¢ | +0.0024 (+0.0011, +0.0040) |
| earlier_theta | yes | 0.1569 | 0.1543 | 0.4679 | 2.2¢ | +0.0003 (-0.0002, +0.0008) |
| 2023_base | yes | 0.1590 | 0.1567 | 0.4734 | 5.4¢ | +0.0025 (+0.0011, +0.0040) |
| 2023_theta | yes | 0.1569 | 0.1544 | 0.4680 | 2.3¢ | +0.0003 (-0.0002, +0.0008) |
| 2023-24_base | yes | 0.1590 | 0.1567 | 0.4733 | 5.4¢ | +0.0024 (+0.0011, +0.0040) |
| 2023-24_theta | yes | 0.1569 | 0.1543 | 0.4679 | 2.3¢ | +0.0003 (-0.0002, +0.0008) |
| 2023-25_base | yes | 0.1590 | 0.1567 | 0.4733 | 5.4¢ | +0.0024 (+0.0011, +0.0040) |
| 2023-25_theta | yes | 0.1569 | 0.1543 | 0.4679 | 2.2¢ | +0.0003 (-0.0002, +0.0008) |
| 2026_base | no | 0.1590 | 0.1567 | 0.4733 | 5.4¢ | +0.0024 (+0.0011, +0.0040) |
| 2026_theta | no | 0.1569 | 0.1543 | 0.4679 | 2.2¢ | +0.0003 (-0.0002, +0.0008) |
| 2023-26_base | no | 0.1590 | 0.1567 | 0.4733 | 5.4¢ | +0.0024 (+0.0011, +0.0040) |
| 2023-26_theta | no | 0.1569 | 0.1543 | 0.4679 | 2.2¢ | +0.0003 (-0.0002, +0.0008) |

## Evaluation season all: 4,291 games, 196,625 observations

| Forecast | Earlier | MSPE (Brier) | MSPE, game-weighted | Log loss | RMS diff vs Kalshi | Gap vs Kalshi (95% CI) |
|---|---|---|---|---|---|---|
| kalshi |  | 0.1573 | 0.1544 | 0.4694 |  |  |
| earlier_base |  | 0.1592 | 0.1568 | 0.4739 | 5.7¢ | +0.0019 (+0.0006, +0.0032) |
| earlier_theta |  | 0.1576 | 0.1547 | 0.4704 | 2.3¢ | +0.0003 (-0.0001, +0.0007) |
| 2023_base |  | 0.1593 | 0.1569 | 0.4741 | 5.8¢ | +0.0020 (+0.0007, +0.0032) |
| 2023_theta |  | 0.1577 | 0.1548 | 0.4706 | 2.4¢ | +0.0004 (-0.0000, +0.0007) |
| 2023-24_base |  | 0.1592 | 0.1568 | 0.4739 | 5.7¢ | +0.0019 (+0.0006, +0.0032) |
| 2023-24_theta |  | 0.1576 | 0.1547 | 0.4704 | 2.3¢ | +0.0003 (-0.0001, +0.0007) |
| 2023-25_base |  | 0.1592 | 0.1568 | 0.4739 | 5.7¢ | +0.0019 (+0.0006, +0.0032) |
| 2023-25_theta |  | 0.1576 | 0.1547 | 0.4704 | 2.3¢ | +0.0003 (-0.0001, +0.0007) |
| 2026_base |  | 0.1592 | 0.1568 | 0.4739 | 5.7¢ | +0.0019 (+0.0006, +0.0032) |
| 2026_theta |  | 0.1576 | 0.1547 | 0.4704 | 2.3¢ | +0.0003 (-0.0001, +0.0007) |
| 2023-26_base |  | 0.1592 | 0.1568 | 0.4739 | 5.7¢ | +0.0019 (+0.0006, +0.0032) |
| 2023-26_theta |  | 0.1576 | 0.1547 | 0.4704 | 2.3¢ | +0.0003 (-0.0001, +0.0007) |

## By inning (all seasons): Kalshi vs 2023-26_theta

| Innings | Observations | Kalshi MSPE | Model MSPE | Gap (95% CI) |
|---|---|---|---|---|
| 1-3 | 65,187 | 0.2147 | 0.2149 | +0.0002 (-0.0002, +0.0005) |
| 4-6 | 67,672 | 0.1592 | 0.1597 | +0.0005 (-0.0000, +0.0010) |
| 7-9 | 62,186 | 0.0942 | 0.0946 | +0.0004 (-0.0001, +0.0009) |
| 10+ | 1,580 | 0.1845 | 0.1814 | -0.0031 (-0.0066, +0.0006) |

## Price movement (all seasons): 2023-26_theta vs Kalshi at the same plate appearance

| Measure | Value |
|---|---|
| Mean / median absolute gap | 1.6¢ / 1.1¢ |
| Share within 2¢ / 5¢ | 71% / 96% |
| Correlation of changes between consecutive observations (n = 192,334) | 0.971 |
| Slope of Kalshi change on model change | 0.981 |
| When the model moves ≥5¢ (n = 48,953), Kalshi moves the same way | 99.3% |

## Calibration (all seasons)

Within each forecast bin: mean forecast vs observed home win rate.

| Bin | Kalshi n | Kalshi mean | Kalshi actual | Model n | Model mean | Model actual |
|---|---|---|---|---|---|---|
| 0.0-0.1 | 25,990 | 0.039 | 0.040 | 24,381 | 0.037 | 0.037 |
| 0.1-0.2 | 13,948 | 0.148 | 0.137 | 13,695 | 0.150 | 0.127 |
| 0.2-0.3 | 13,625 | 0.251 | 0.242 | 13,224 | 0.250 | 0.228 |
| 0.3-0.4 | 14,754 | 0.351 | 0.351 | 15,316 | 0.352 | 0.331 |
| 0.4-0.5 | 19,717 | 0.452 | 0.460 | 19,942 | 0.453 | 0.451 |
| 0.5-0.6 | 28,462 | 0.551 | 0.548 | 28,209 | 0.551 | 0.546 |
| 0.6-0.7 | 20,498 | 0.647 | 0.632 | 21,853 | 0.646 | 0.625 |
| 0.7-0.8 | 15,048 | 0.749 | 0.745 | 15,761 | 0.749 | 0.750 |
| 0.8-0.9 | 16,221 | 0.851 | 0.848 | 16,331 | 0.851 | 0.852 |
| 0.9-1.0 | 28,362 | 0.959 | 0.966 | 27,913 | 0.963 | 0.964 |

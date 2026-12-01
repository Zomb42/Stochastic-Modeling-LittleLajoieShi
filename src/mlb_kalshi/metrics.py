"""Accuracy measures for comparing the Markov chain's forecasts with Kalshi prices.

Notation (also used in docs/model_and_results.md, section 5):

    g = 1, ..., G          evaluation games
    j = 1, ..., n_g        eligible plate appearances (PAs) in game g, in game order
    N = n_1 + ... + n_G    total observations
    Y_g in {0, 1}          1 if the home team won game g
    p_gj                   a forecast of P(home win) made just before the first pitch of PA j

A forecast is updated once per plate appearance. Nothing is averaged over minutes, hours, or seasons
before scoring: every (g, j) pair is one squared error.

Mean squared prediction error (MSPE, also called the Brier score), weighting every PA equally:

    MSPE = (1 / N) * sum_g sum_j (p_gj - Y_g)^2

Game-weighted MSPE, weighting every game equally regardless of how many PAs it has:

    MSPE_game = (1 / G) * sum_g [ (1 / n_g) * sum_j (p_gj - Y_g)^2 ]

Mean squared difference between two forecasts, the model m and Kalshi k (no outcome involved):

    MSD = (1 / N) * sum_g sum_j (m_gj - k_gj)^2

The three are linked by an exact identity:

    MSPE_m - MSPE_k = MSD + (2 / N) * sum_g sum_j (m_gj - k_gj) * (k_gj - Y_g)

Confidence intervals for MSPE_m - MSPE_k resample whole games with replacement (PAs within one game
share the outcome Y_g, so they are not independent).
"""

import numpy as np


def squared_errors(p, y):
    """(p_gj - Y_g)^2 for every observation."""
    p, y = np.asarray(p, float), np.asarray(y, float)
    return (p - y) ** 2


def mspe(p, y):
    """PA-weighted mean squared prediction error (Brier score)."""
    return float(squared_errors(p, y).mean())


def game_weighted_mspe(p, y, games):
    """Average over games of each game's own MSPE."""
    _, inverse = np.unique(np.asarray(games), return_inverse=True)
    per_game = np.bincount(inverse, weights=squared_errors(p, y)) / np.bincount(inverse)
    return float(per_game.mean())


def per_game_mspe(p, y, games):
    """{game id: that game's MSPE} for one forecast."""
    ids, inverse = np.unique(np.asarray(games), return_inverse=True)
    per_game = np.bincount(inverse, weights=squared_errors(p, y)) / np.bincount(inverse)
    return dict(zip(ids.tolist(), per_game.tolist()))


def mean_squared_difference(m, k):
    """MSD between two forecasts of the same observations."""
    m, k = np.asarray(m, float), np.asarray(k, float)
    return float(((m - k) ** 2).mean())


def log_loss(p, y, eps=1e-6):
    p, y = np.clip(np.asarray(p, float), eps, 1 - eps), np.asarray(y, float)
    return float((-(y * np.log(p) + (1 - y) * np.log(1 - p))).mean())


def game_bootstrap(games, n_boot=1000, seed=0):
    """Resampling plan: picks[b, i] = how often game i is drawn in bootstrap replicate b."""
    ids, inverse = np.unique(np.asarray(games), return_inverse=True)
    rng = np.random.default_rng(seed)
    draws = rng.integers(0, len(ids), size=(n_boot, len(ids)))
    picks = np.stack([np.bincount(d, minlength=len(ids)) for d in draws])
    return inverse, np.bincount(inverse), picks


def bootstrap_gap(err_a, err_b, plan):
    """Mean of err_a - err_b with a 95% game-bootstrap interval. `plan` comes from game_bootstrap."""
    inverse, per_game_n, picks = plan
    gap = np.asarray(err_a, float) - np.asarray(err_b, float)
    boot = (picks @ np.bincount(inverse, weights=gap)) / (picks @ per_game_n)
    return float(gap.mean()), float(np.percentile(boot, 2.5)), float(np.percentile(boot, 97.5))

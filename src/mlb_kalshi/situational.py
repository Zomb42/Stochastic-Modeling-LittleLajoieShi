"""Situational transition matrices and a fading θ: two extensions of model.WinModel.

Both can be switched off, and then the model is exactly model.WinModel (tests/test_situational.py).

1. Situational matrices. Each half-inning uses the transition matrix of its group: the inning group
   (1-3, 4-6, 7+; extra innings count as 7+) crossed with the batting team's lead when the half-inning
   began (behind, tied, ahead), 3 x 3 = 9 groups. The lead is read at the start of the half-inning,
   not at each plate appearance (PA): grouping by the current score labels the PAs in the middle of a
   rally "ahead", which makes that group look like it hits better than it does. Reading it at the start
   also keeps one matrix for a whole half-inning, so the run-distribution recursion is unchanged.

   Rows with few PAs are shrunk toward the league-wide (pooled) matrix P:

       P_g(s -> s', r) = (C_g(s -> s', r) + alpha * P(s -> s', r)) / (n_g(s) + alpha)

   C_g counts group g's transitions and n_g(s) its PAs from state s, so each row borrows alpha
   pseudo-PAs from the league average. Well-populated rows barely move; a row seen 30 times moves a lot.

2. Fading θ. Inning i uses θ_i = θ0 * w_i; every extra inning uses w_10. The home team bats with +θ_i
   and the away team with -θ_i, as before. θ0 is solved per game so that the first-pitch P(home win)
   still equals Kalshi's pregame price. Two shapes:
       exponential  w_i = rho ** (i - 1)          (rho = 1: no fading)
       step         w_i = 1 for i <= 5, lam after  (the starting pitcher usually leaves around then)

The tilt uses the run values v = r + RE(s') - RE(s) of the pooled matrix for every group.
"""

from collections import defaultdict

import numpy as np

from .model import (D, EMPTY, END, K, MAX_RUNS_PA, N_STATES, RUNNER_ON_2B, normalize, state_index,
                    transition_counts)
from .simulate import cumulative, half_innings

INNING_GROUPS = ("1-3", "4-6", "7+")
LEAD_GROUPS = ("behind", "tied", "ahead")
N_INNINGS = 10                      # innings 1-9, then one entry shared by every extra inning
STEP_AFTER = 5                      # step schedule: full θ through the 5th inning


def inning_group(inning):
    inning = int(inning)
    return 0 if inning <= 3 else 1 if inning <= 6 else 2


def lead_group(lead):
    """0 behind, 1 tied, 2 ahead (lead of the batting team)."""
    return int(np.sign(lead)) + 1


def batting_lead(half, score_diff):
    """Lead of the batting team, from the home-minus-away score difference."""
    return int(score_diff) if half == "bottom" else -int(score_diff)


def add_start_lead(rows):
    """Give each transition row 'start_lead': the batting team's lead when its half-inning began."""
    start = {}
    for row in sorted(rows, key=lambda r: (r["gamePk"], int(r["pa_index"]))):
        key = (row["gamePk"], row["inning"], row["half"])
        start.setdefault(key, batting_lead(row["half"], row["score_diff"]))
        row["start_lead"] = start[key]
    return rows


def group_of(row):
    return inning_group(row["inning"]), lead_group(row["start_lead"])


def grouped_counts(rows):
    """C[i, l, r, s, s']: transition counts for inning group i and start-lead group l.
    Rows need 'start_lead' (see add_start_lead)."""
    by_group = defaultdict(list)
    for row in rows:
        by_group[group_of(row)].append(row)
    C = np.zeros((3, 3, MAX_RUNS_PA + 1, N_STATES, N_STATES))
    for (i, l), subset in by_group.items():
        C[i, l] = transition_counts(subset)
    return C


def smoothed_kernels(C_groups, alpha):
    """Situational matrices shrunk toward the pooled matrix with alpha pseudo-PAs per row.
    Returns (kernels[3, 3, 5, 25, 25], pooled matrix)."""
    pooled = normalize(C_groups.sum(axis=(0, 1)))
    n = C_groups.sum(axis=(2, 4), keepdims=True)                      # PAs from each state, per group
    kernels = (C_groups + alpha * pooled) / np.maximum(n + alpha, 1e-300)
    return kernels, pooled


def pooled_kernels(M):
    """The original model as a special case: the same matrix for all 9 groups."""
    return np.broadcast_to(M, (3, 3) + M.shape)


def exponential_weights(rho):
    return float(rho) ** np.arange(N_INNINGS)


def step_weights(lam):
    w = np.ones(N_INNINGS)
    w[STEP_AFTER:] = lam
    return w


def tilt_many(Ms, thetas, RE):
    """model.tilt for a stack of matrices Ms[b] and strengths thetas[b]."""
    value = np.arange(MAX_RUNS_PA + 1)[:, None, None] + RE[None, None, :] - RE[None, :, None]
    W = Ms * np.exp(np.asarray(thetas, float)[:, None, None, None] * value[None])
    return W / W.sum(axis=(1, 3), keepdims=True).clip(min=1e-300)


def run_distributions(Ms):
    """R[b, s, k] = P(k more runs before three outs | state s) for each matrix Ms[b].

    Same quantity as model.run_distribution, solved exactly run count by run count instead of by
    iteration. A PA scores 0..4 runs, so for transient states T:
        R_T[:, k] = M_0 R_T[:, k] + sum_{r=1..4} M_r R_T[:, k - r] + M_k[:, END]
    which is one linear solve with (I - M_0) per k.
    """
    Ms = np.asarray(Ms)
    B = Ms.shape[0]
    inv = np.linalg.inv(np.eye(END) - Ms[:, 0, :END, :END])
    R = np.zeros((B, N_STATES, K + 1))
    R[:, END, 0] = 1.0
    for k in range(K + 1):
        rhs = Ms[:, k, :END, END].copy() if k <= MAX_RUNS_PA else np.zeros((B, END))
        for r in range(1, min(k, MAX_RUNS_PA) + 1):
            rhs += np.einsum("bij,bj->bi", Ms[:, r, :END, :END], R[:, :END, k - r])
        R[:, :END, k] = np.einsum("bij,bj->bi", inv, rhs)
    return R


def _kernel_stack(kernels):
    """Matrices for (inning 1..10, lead group) -> (10, 3, 5, 25, 25)."""
    groups = np.array([inning_group(i) for i in range(1, N_INNINGS + 1)])
    return kernels[groups[:, None], np.arange(3)[None, :]]


class SituationalWinModel:
    """P(home win) from any regular-season state with situational matrices and an inning-varying θ.

    kernels: (3, 3, 5, 25, 25), indexed [inning group, start-lead group] (pooled_kernels(M) for one matrix).
    theta0, weights: θ_i = theta0 * weights[i - 1] for innings 1-9, weights[9] for every extra inning.
    RE: run expectancy of the pooled matrix, which defines the run values used by the tilt.
    """

    def __init__(self, kernels, theta0, weights, RE):
        stack = _kernel_stack(np.asarray(kernels)).reshape(-1, MAX_RUNS_PA + 1, N_STATES, N_STATES)
        thetas = np.repeat(theta0 * np.asarray(weights, float), 3)
        shape = (N_INNINGS, 3, N_STATES, K + 1)
        self.home = run_distributions(tilt_many(stack, thetas, RE)).reshape(shape)     # [inning-1, lead group]
        self.away = run_distributions(tilt_many(stack, -thetas, RE)).reshape(shape)
        d = np.arange(-D, D + 1)
        self.home_lead_group = np.sign(d) + 1          # home batting: its lead is d
        self.away_lead_group = np.sign(-d) + 1         # away batting: its lead is -d
        self.extra_tie = self._extra_tie()
        self.bottom = {10: self._bottom_late(10, d), 9: self._bottom_late(9, d)}
        self.top = {10: self._shift(self.away[9], RUNNER_ON_2B, self.bottom[10], -1, self.away_lead_group)}
        for i in range(9, 0, -1):
            if i < 9:
                self.bottom[i] = self._shift(self.home[i - 1], EMPTY, self.top[i + 1], +1, self.home_lead_group)
            self.top[i] = self._shift(self.away[i - 1], EMPTY, self.bottom[i], -1, self.away_lead_group)

    def _extra_tie(self):
        """P(home win | tied at the start of an extra inning). Away bats tied; home then bats
        behind (if away scored) or tied. Solves x = P(home wins this inning) + P(still tied) * x."""
        a = self.away[9, 1, RUNNER_ON_2B]
        win = tie = 0.0
        for k in range(K + 1):
            h = self.home[9, 0 if k > 0 else 1, RUNNER_ON_2B]
            win += a[k] * (1 - h[:k + 1].sum())
            tie += a[k] * h[k]
        return win / (1 - tie)

    @staticmethod
    def _shift(R_inning, start, values, sign, lead_groups):
        """E[values(d + sign * runs)] for every d, where the runs come from the matrix of d's lead group."""
        runs = R_inning[lead_groups, start]                                   # (2D+1, K+1)
        idx = np.clip(np.arange(2 * D + 1)[:, None] + sign * np.arange(K + 1)[None, :], 0, 2 * D)
        return (values[idx] * runs).sum(axis=1)

    def _late(self, runs, d):
        """Inning >= 9, home batting with remaining runs ~ runs[j] at score difference d[j]."""
        cum = np.concatenate([np.zeros((len(d), 1)), np.cumsum(runs, axis=1)], axis=1)   # P(runs < k)
        need = np.clip(-d, 0, K + 1)
        rows = np.arange(len(d))
        win = 1 - cum[rows, np.clip(need + 1, 0, K + 1)]
        tie = np.where(need <= K, runs[rows, np.clip(need, 0, K)], 0.0)
        return np.where(d > 0, 1.0, win + tie * self.extra_tie)

    def _bottom_late(self, inning, d):
        start = RUNNER_ON_2B if inning >= 10 else EMPTY
        return self._late(self.home[inning - 1][self.home_lead_group, start], d)

    def win_prob(self, inning, half, outs, bases, d, start_d):
        """d: home - away now. start_d: home - away when this half-inning began (picks the matrix)."""
        i, d = min(int(inning), 10), int(np.clip(d, -D, D))
        s = state_index(outs, bases)
        if half == "top":
            dist = self.away[i - 1, lead_group(-int(start_d)), s]
            return float(self.bottom[i][np.clip(D + d - np.arange(K + 1), 0, 2 * D)] @ dist)
        dist = self.home[i - 1, lead_group(int(start_d)), s]
        if int(inning) >= 9:
            return float(self._late(dist[None, :], np.array([d]))[0])
        return float(self.top[i + 1][np.clip(D + d + np.arange(K + 1), 0, 2 * D)] @ dist)

    def pregame(self):
        return float(self.top[1][D])


def theta_curve(kernels, weights, RE, lo=-0.6, hi=0.6, n=241):
    """First-pitch P(home win) on a θ0 grid (the same default grid as model.theta_grid)."""
    thetas = np.linspace(lo, hi, n)
    pregame = np.array([SituationalWinModel(kernels, t, weights, RE).pregame() for t in thetas])
    if not np.all(np.diff(pregame) > 0):
        raise ValueError("First-pitch win probability is not increasing on the θ0 grid")
    return thetas, pregame


def simulate_games(kernels, weights, RE, theta0s, rng, grid_step=0.005, max_innings=40):
    """Play one game per entry of theta0s, one PA at a time, with the matrix of each half-inning's group
    and that inning's θ. θ0 is rounded to grid_step so samplers can be shared across games.
    Returns final runs, last inning played, and walk-off flags (same rules as simulate.games)."""
    grid, which = np.unique(np.round(np.asarray(theta0s) / grid_step) * grid_step, return_inverse=True)
    stack = _kernel_stack(np.asarray(kernels)).reshape(-1, MAX_RUNS_PA + 1, N_STATES, N_STATES)
    blocks = N_INNINGS * 3
    home_cum, away_cum = [], []
    for t in grid:
        thetas = np.repeat(t * np.asarray(weights, float), 3)
        home_cum += [cumulative(M) for M in tilt_many(stack, thetas, RE)]
        away_cum += [cumulative(M) for M in tilt_many(stack, -thetas, RE)]
    home_cum, away_cum = np.stack(home_cum), np.stack(away_cum)

    n = len(which)
    H, A = np.zeros(n, int), np.zeros(n, int)
    done, walk_off = np.zeros(n, bool), np.zeros(n, bool)
    last_inning = np.ones(n, int)
    for inning in range(1, max_innings + 1):
        start = RUNNER_ON_2B if inning >= 10 else EMPTY
        base = which * blocks + (min(inning, 10) - 1) * 3
        play = ~done
        res = half_innings(away_cum, np.full(play.sum(), start), rng,
                           group=base[play] + np.sign(A - H)[play] + 1)
        A[play] += res["runs"]
        last_inning[play] = inning
        if inning >= 9:
            done |= H > A                                          # bottom half not played
        play = ~done
        need = (A - H + 1)[play] if inning >= 9 else None
        res = half_innings(home_cum, np.full(play.sum(), start), rng, need=need,
                           group=base[play] + np.sign(H - A)[play] + 1)
        H[play] += res["runs"]
        walk_off[play] = res["walk_off"]
        if inning >= 9:
            done |= H != A
        if done.all():
            break
    return {"home": H, "away": A, "innings": last_inning, "walk_off": walk_off, "unfinished": ~done}

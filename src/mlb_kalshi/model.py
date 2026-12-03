"""Absorbing Markov-chain win probability for regular-season MLB games.

Half-inning chain: 24 transient base/out states, indexed outs * 8 + base mask
(1B = 1, 2B = 2, 3B = 4), plus END (three outs) at index 24. A plate-appearance
transition moves s -> s' and scores r runs. M[r, s, s'] holds those probabilities.

Game layer: the runs a team scores in the rest of a half-inning (distribution R)
feed a backward recursion over innings and score difference d = home - away.
Regular-season rules: the bottom of the 9th+ is skipped when home leads, a walk-off
counts as a home win once home's runs exceed the deficit (stopping the inning early
does not change who wins), and every extra half-inning starts with a runner on 2nd.

Team strength theta tilts each transition by its run value
v = r + RE(s') - RE(s):  P_theta(s -> s', r) is proportional to P(s -> s', r) * exp(theta * v),
with +theta while home bats and -theta while away bats; each row is renormalized.
"""

import csv
from pathlib import Path

import numpy as np

END, N_STATES, MAX_RUNS_PA = 24, 25, 4
EMPTY, RUNNER_ON_2B = 0, 2          # 0 outs, bases empty / 0 outs, runner on 2nd
K = 30                              # largest run total tracked for the rest of a half-inning
D = 40                              # score differences are clamped to [-D, D]
MASK = {"1B": 1, "2B": 2, "3B": 4}


def state_index(outs, bases):
    outs = int(outs)
    if outs >= 3:
        return END
    return outs * 8 + sum(MASK[b] for b in bases.split("|") if b)


def read_transitions(paths, seasons=None):
    rows = []
    for path in paths:
        with Path(path).open(newline="", encoding="utf-8") as source:
            rows += [r for r in csv.DictReader(source) if seasons is None or r["season"] in seasons]
    return rows


def transition_of(row):
    """(runs, s, s') for one PA row, or None when the PA's full outcome is unknown."""
    s = state_index(row["outs"], row["bases"])
    if row["terminal"]:
        if int(row["next_outs"]) < 3:
            return None   # walk-off or called game: the PA's full outcome is unknown
        nxt = END         # game ended on the third out
    elif (row["next_inning"], row["next_half"]) != (row["inning"], row["half"]):
        nxt = END
    else:
        nxt = state_index(row["next_outs"], row["next_bases"])
    runs = int(row["runs"])
    if not 0 <= runs <= MAX_RUNS_PA or (nxt != END and nxt // 8 < s // 8):
        raise ValueError(f"Impossible transition in game {row['gamePk']} PA {row['pa_index']}")
    return runs, s, nxt


def transition_counts(rows):
    """Count PA transitions within a half-inning: C[r, s, s']."""
    C = np.zeros((MAX_RUNS_PA + 1, N_STATES, N_STATES))
    for row in rows:
        t = transition_of(row)
        if t is not None:
            C[t] += 1
    return C


def counts_from_export(path):
    """Rebuild C[r, s, s'] from a transitions_with_runs_*.csv export written by scripts.fit_baselines."""
    def parse(name):
        if name == "3 outs":
            return END
        outs, _, bases = name.split()
        return int(outs) * 8 + sum(bit for char, bit in zip(bases, (1, 2, 4)) if char != "_")

    C = np.zeros((MAX_RUNS_PA + 1, N_STATES, N_STATES))
    with Path(path).open(newline="", encoding="utf-8") as source:
        for row in csv.DictReader(source):
            C[int(row["runs"]), parse(row["from"]), parse(row["to"])] = float(row["count"])
    return C


def normalize(C):
    totals = C.sum(axis=(0, 2))
    if (totals[:END] == 0).any():
        raise ValueError(f"No data for states {np.flatnonzero(totals[:END] == 0)}")
    M = C / np.where(totals > 0, totals, 1)[None, :, None]
    return M


def run_distribution(M, tol=1e-13):
    """R[s, k] = P(k more runs score before three outs | state s)."""
    R = np.zeros((N_STATES, K + 1))
    R[END, 0] = 1.0
    for _ in range(500):
        new = np.zeros_like(R)
        new[END, 0] = 1.0
        for r in range(MAX_RUNS_PA + 1):
            new[:END, r:] += M[r, :END] @ R[:, :K + 1 - r]
        done = np.abs(new - R).max() < tol
        R = new
        if done:
            break
    return R


def run_expectancy(M):
    R = run_distribution(M)
    return R @ np.arange(K + 1)


def tilt(M, theta, RE):
    if theta == 0:
        return M
    value = np.arange(MAX_RUNS_PA + 1)[:, None, None] + RE[None, None, :] - RE[None, :, None]
    W = M * np.exp(theta * value)
    return W / W.sum(axis=(0, 2), keepdims=True).clip(min=1e-300)


class WinModel:
    """P(home win) from any regular-season state, for a baseline matrix and one theta."""

    def __init__(self, M, theta=0.0, RE=None):
        RE = run_expectancy(M) if RE is None else RE
        self.theta = theta
        self.R = {"home": run_distribution(tilt(M, theta, RE)),
                  "away": run_distribution(tilt(M, -theta, RE))}
        a, h = self.R["away"][RUNNER_ON_2B], self.R["home"][RUNNER_ON_2B]
        h_more = 1 - np.cumsum(h)                                  # P(home runs > k)
        ties = float(a @ h)                                        # both score the same
        self.extra_tie = float(a @ h_more) / (1 - ties)            # P(home win | tied, extras)
        d = np.arange(-D, D + 1)
        self.bottom = {}   # start of bottom of inning i (10 = any extra inning), by d
        self.top = {}      # start of top of inning i, by d
        for i in (10, 9):
            self.bottom[i] = self._bottom_late(self.R["home"][self._start(i)], d)
        self.top[10] = self._top(10, self._start(10), d)
        for i in range(9, 0, -1):
            if i < 9:
                self.bottom[i] = self._shift_mean(self.R["home"][EMPTY], self.top[i + 1], +1)
            self.top[i] = self._shift_mean(self.R["away"][EMPTY], self.bottom[i], -1)

    @staticmethod
    def _start(inning):
        return RUNNER_ON_2B if inning >= 10 else EMPTY

    def _bottom_late(self, runs, d):
        """Inning >= 9, home batting with runs ~ `runs` from here: needs runs > -d to win."""
        cum = np.concatenate([[0.0], np.cumsum(runs)])            # cum[k] = P(runs < k)
        need = np.clip(-d, 0, K + 1)                              # runs needed to tie
        win = 1 - cum[np.clip(need + 1, 0, K + 1)]
        tie = np.where(need <= K, runs[np.clip(need, 0, K)], 0.0)
        return np.where(d > 0, 1.0, win + tie * self.extra_tie)

    def _top(self, inning, state, d):
        return self._shift_mean(self.R["away"][state], self.bottom[min(inning, 10)], -1)

    @staticmethod
    def _shift_mean(runs, values, sign):
        """E[values(d + sign * runs)] for every d, clamping d to [-D, D]."""
        idx = np.arange(2 * D + 1)[:, None] + sign * np.arange(K + 1)[None, :]
        return values[np.clip(idx, 0, 2 * D)] @ runs

    def win_prob(self, inning, half, outs, bases, d):
        inning, d = int(inning), int(np.clip(d, -D, D))
        s = state_index(outs, bases)
        if half == "top":
            dist = self.R["away"][s]
            later = self.bottom[min(inning, 10)]
            return float(later[np.clip(D + d - np.arange(K + 1), 0, 2 * D)] @ dist)
        dist = self.R["home"][s]
        if inning >= 9:
            return float(self._bottom_late(dist, np.array([d]))[0])
        later = self.top[inning + 1]
        return float(later[np.clip(D + d + np.arange(K + 1), 0, 2 * D)] @ dist)

    def pregame(self):
        return float(self.top[1][D])


def theta_grid(M, lo=-0.6, hi=0.6, n=241):
    """First-pitch P(home win) on a theta grid. |theta| <= 0.6 covers pregame prices of about 1-99%.

    Much larger |theta| is avoided: the strong team's runs then exceed the K-run cap often enough
    that the truncated curve stops increasing, and inversion needs a strictly increasing curve.
    """
    RE = run_expectancy(M)
    thetas = np.linspace(lo, hi, n)
    pregame = np.array([WinModel(M, t, RE).pregame() for t in thetas])
    if not np.all(np.diff(pregame) > 0):
        raise ValueError("First-pitch win probability is not increasing on the theta grid")
    return thetas, pregame


def solve_theta(target, thetas, pregame):
    """Invert the (increasing) pregame curve by linear interpolation."""
    if not pregame[0] < target < pregame[-1]:
        raise ValueError(f"Pregame probability {target} outside the theta grid")
    return float(np.interp(target, pregame, thetas))

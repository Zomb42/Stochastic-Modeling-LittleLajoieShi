"""Monte Carlo simulation of the plate-appearance Markov chain.

model.WinModel computes P(home win) exactly through a recursion over run distributions. This module
plays games forward one plate appearance (PA) at a time, drawing each transition from the same
matrix, so that:

1. the exact recursion can be checked against simulated win rates, and
2. path statistics the recursion does not report (PAs per half-inning, whether a runner reached
   third base, extra innings, final margins) can be compared with held-out games.

Each PA draws one outcome k = runs * 25 + next_state from the current state's row of M. Many
half-innings run in parallel as numpy arrays. Regular-season rules match model.py: the bottom of the
9th or later is skipped when home leads, it stops as soon as home takes the lead (walk-off; only the
winning run counts unless the PA was a home run), and every extra half-inning starts with a runner
on 2nd.
"""

import numpy as np

from .model import EMPTY, END, MAX_RUNS_PA, N_STATES, RUNNER_ON_2B, state_index, tilt

N_OUTCOMES = (MAX_RUNS_PA + 1) * N_STATES
OUTS = np.arange(N_STATES) // 8                                       # END -> 3
BASE_MASK = np.where(np.arange(N_STATES) < END, np.arange(N_STATES) % 8, 0)
ON_THIRD = (BASE_MASK & 4) > 0
IN_SCORING_POSITION = (BASE_MASK & 6) > 0                              # runner on 2nd or 3rd
THIRD_FEWER_THAN_2_OUTS = ON_THIRD & (OUTS < 2)


def _home_run_table():
    """IS_HR[s, k]: outcome k from state s clears the bases with every runner plus the batter scoring."""
    table = np.zeros((N_STATES, N_OUTCOMES), bool)
    for s in range(END):
        runs = bin(BASE_MASK[s]).count("1") + 1
        if runs <= MAX_RUNS_PA:
            table[s, runs * N_STATES + OUTS[s] * 8] = True
    return table


IS_HR = _home_run_table()


def cumulative(M):
    """cum[s, k] = P(outcome index <= k | state s) with outcome k = runs * 25 + next state."""
    P = M.transpose(1, 0, 2).reshape(N_STATES, N_OUTCOMES)
    cum = np.cumsum(P, axis=1)
    cum[:END, -1] = 1.0                                                # absorb rounding
    return cum


def samplers(M, thetas, RE):
    """Stacked samplers for a set of θ values: (home batting, away batting), each (len(thetas), 25, 125)."""
    home = np.stack([cumulative(tilt(M, t, RE)) for t in thetas])
    away = np.stack([cumulative(tilt(M, -t, RE)) for t in thetas])
    return home, away


def half_innings(cum, start, rng, need=None, group=None):
    """Play half-innings in parallel until three outs, or until `need` runs score (walk-off).

    cum: (25, 125) sampler, or (B, 25, 125) with `group` giving each half-inning's block.
    start: start state of each half-inning. need: runs that end the game, one per half-inning.
    """
    state = np.array(start, int)
    n = len(state)
    runs, pas, third_pas = (np.zeros(n, int) for _ in range(3))
    reached_third, scoring_position, third_lt2, walk_off = (np.zeros(n, bool) for _ in range(4))
    active = state != END
    while active.any():
        idx = np.flatnonzero(active)
        s = state[idx]
        pas[idx] += 1
        third_pas[idx] += ON_THIRD[s]
        reached_third[idx] |= ON_THIRD[s]
        scoring_position[idx] |= IN_SCORING_POSITION[s]
        third_lt2[idx] |= THIRD_FEWER_THAN_2_OUTS[s]
        rows = cum[s] if group is None else cum[group[idx], s]
        k = (rows < rng.random(len(idx))[:, None]).sum(axis=1)
        r, nxt = np.divmod(k, N_STATES)
        runs[idx] += r
        state[idx] = nxt
        if need is not None:
            won = runs[idx] >= need[idx]
            if won.any():
                w = idx[won]
                runs[w] = np.where(IS_HR[s[won], k[won]], runs[w], need[w])
                walk_off[w] = True
                state[w] = END
        active = state != END
    return {"runs": runs, "pas": pas, "third_pas": third_pas, "reached_third": reached_third,
            "scoring_position": scoring_position, "third_lt2": third_lt2, "walk_off": walk_off}


def games(home_cum, away_cum, n, rng, group=None, inning=1, half="top", outs=0, bases="",
          home=0, away=0, max_innings=40):
    """Simulate n games from one situation (default: first pitch, 0-0).

    home_cum / away_cum: samplers used while the home / away team bats; with `group`, (B, 25, 125)
    stacks indexed per game. Returns final runs, the last inning played, and walk-off flags.
    """
    H, A = np.full(n, home), np.full(n, away)
    done = np.zeros(n, bool)
    walk_off = np.zeros(n, bool)
    last_inning = np.full(n, inning)
    first = state_index(outs, bases)
    if half == "bottom" and inning >= 9:
        done |= H > A
    while not done.all() and inning <= max_innings:
        default = RUNNER_ON_2B if inning >= 10 else EMPTY
        if half == "top":
            play = ~done
            res = half_innings(away_cum, np.full(play.sum(), first if first is not None else default), rng,
                               group=None if group is None else group[play])
            A[play] += res["runs"]
            last_inning[play] = inning
            half = "bottom"
        else:
            if inning >= 9:
                done |= H > A                                      # bottom half not played
            play = ~done
            need = (A - H + 1)[play] if inning >= 9 else None
            res = half_innings(home_cum, np.full(play.sum(), first if first is not None else default), rng,
                               need=need, group=None if group is None else group[play])
            H[play] += res["runs"]
            walk_off[play] = res["walk_off"]
            last_inning[play] = inning
            if inning >= 9:
                done |= H != A
            half, inning = "top", inning + 1
        first = None
    return {"home": H, "away": A, "innings": last_inning, "walk_off": walk_off, "unfinished": ~done}


def win_rate(M, theta, RE, n, rng, **situation):
    """Simulated P(home win) from a situation, with its Monte Carlo standard error."""
    home_cum, away_cum = (c[0] for c in samplers(M, [theta], RE))
    result = games(home_cum, away_cum, n, rng, **situation)
    p = float((result["home"] > result["away"]).mean())
    return p, (p * (1 - p) / n) ** 0.5

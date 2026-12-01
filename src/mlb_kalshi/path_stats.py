"""Multi-step path statistics of a half-inning: exact values from the chain, and observed values.

The transition matrix is fitted to one-step frequencies, so one-step quantities match the training
data by construction. Quantities that depend on whole paths (how many PAs a half-inning lasts, whether
a runner ever stands on third base, how many runs score from a given state) are not fitted directly.
Comparing them with games the matrix never saw tests the Markov assumption itself.

Exact values use standard absorbing-chain results. With Q the 24 x 24 transient block of the
runs-collapsed matrix P(s -> s'):

    N = (I - Q)^-1                     fundamental matrix; N[a, b] = expected number of PAs that start
                                       in state b during a half-inning that starts in state a
    h_A = Q h_A, h_A = 1 on A          h_A[a] = P(the half-inning visits a state in A before 3 outs)

"Visits a state" always means "a plate appearance starts in that state".
"""

from itertools import groupby

import numpy as np

from .model import END, run_distribution, run_expectancy, state_index
from .simulate import IN_SCORING_POSITION, ON_THIRD, THIRD_FEWER_THAN_2_OUTS


def transient_block(M):
    return M.sum(axis=0)[:END, :END]


def fundamental_matrix(M):
    return np.linalg.inv(np.eye(END) - transient_block(M))


def hitting_probability(M, target):
    """P(visit a state in `target` before three outs | start state), for each of the 24 states."""
    target = np.asarray(target[:END], bool)
    Q = transient_block(M)
    free = ~target
    h = target.astype(float)
    h[free] = np.linalg.solve(np.eye(free.sum()) - Q[np.ix_(free, free)], Q[np.ix_(free, target)].sum(axis=1))
    return h


def exact_half_inning(M, start):
    """Exact path statistics for a half-inning that starts in state `start`."""
    N = fundamental_matrix(M)[start]
    R = run_distribution(M)[start]
    return {"mean_runs": float(run_expectancy(M)[start]),
            **{f"p_runs_{k}": float(R[k]) for k in range(4)},
            "p_runs_4plus": float(R[4:].sum()),
            "mean_pas": float(N.sum()),
            "p_reached_third": float(hitting_probability(M, ON_THIRD)[start]),
            "mean_pas_with_runner_on_third": float(N[ON_THIRD[:END]].sum()),
            "p_scoring_position": float(hitting_probability(M, IN_SCORING_POSITION)[start]),
            "p_third_fewer_than_2_outs": float(hitting_probability(M, THIRD_FEWER_THAN_2_OUTS)[start])}


def simulated_half_inning(result):
    """The same statistics from simulate.half_innings output."""
    runs = result["runs"]
    return {"mean_runs": runs.mean(), **{f"p_runs_{k}": (runs == k).mean() for k in range(4)},
            "p_runs_4plus": (runs >= 4).mean(), "mean_pas": result["pas"].mean(),
            "p_reached_third": result["reached_third"].mean(),
            "mean_pas_with_runner_on_third": result["third_pas"].mean(),
            "p_scoring_position": result["scoring_position"].mean(),
            "p_third_fewer_than_2_outs": result["third_lt2"].mean()}


def observed_half_innings(rows):
    """Group transitions.csv rows (one per PA, in game order) into half-innings.

    Returns one dict per half-inning: identifiers, start state, the per-PA state sequence, runs from
    each PA to the end of the half-inning, and whether it ended with a third out (half-innings cut
    short by a walk-off or a called game are kept but flagged incomplete).
    """
    out = []
    for (pk, inning, half), group in groupby(rows, key=lambda r: (r["gamePk"], int(r["inning"]), r["half"])):
        group = list(group)
        last = group[-1]
        if last["terminal"]:
            complete = int(last["next_outs"]) >= 3
        else:
            complete = (int(last["next_inning"]), last["next_half"]) != (inning, half)
        states = [state_index(r["outs"], r["bases"]) for r in group]
        runs = [int(r["runs"]) for r in group]
        to_end = np.cumsum(runs[::-1])[::-1]
        out.append({"gamePk": pk, "season": group[0]["season"], "inning": inning, "half": half,
                    "start": states[0], "states": states, "runs_to_end": to_end.tolist(),
                    "runs": int(to_end[0]), "complete": complete,
                    "score_diff_start": int(group[0]["score_diff"])})
    return out


def observed_stats(halves):
    """Path statistics over a list of complete observed half-innings, each with its standard error."""
    runs = np.array([h["runs"] for h in halves])
    pas = np.array([len(h["states"]) for h in halves])
    third = np.array([sum(ON_THIRD[s] for s in h["states"]) for h in halves])
    columns = {
        "mean_runs": runs, **{f"p_runs_{k}": (runs == k).astype(float) for k in range(4)},
        "p_runs_4plus": (runs >= 4).astype(float), "mean_pas": pas.astype(float),
        "p_reached_third": (third > 0).astype(float), "mean_pas_with_runner_on_third": third.astype(float),
        "p_scoring_position": np.array([any(IN_SCORING_POSITION[s] for s in h["states"]) for h in halves], float),
        "p_third_fewer_than_2_outs": np.array([any(THIRD_FEWER_THAN_2_OUTS[s] for s in h["states"])
                                               for h in halves], float)}
    return {name: (float(v.mean()), float(v.std(ddof=1) / len(v) ** 0.5)) for name, v in columns.items()}


def observed_by_state(halves):
    """For each of the 24 states: PAs starting there, mean runs to the end of the half-inning,
    and the share of those PAs after which at least one run scored before the third out."""
    runs = [[] for _ in range(END)]
    for h in halves:
        for s, r in zip(h["states"], h["runs_to_end"]):
            runs[s].append(r)
    return [(len(r), float(np.mean(r)) if r else float("nan"),
             float(np.mean(np.array(r) > 0)) if r else float("nan"),
             float(np.std(r, ddof=1) / len(r) ** 0.5) if len(r) > 1 else float("nan")) for r in runs]


def exact_by_state(M):
    R = run_distribution(M)
    return run_expectancy(M)[:END], 1 - R[:END, 0]


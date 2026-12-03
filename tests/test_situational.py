import unittest

import numpy as np

from src.mlb_kalshi.model import D, WinModel, run_distribution, run_expectancy, solve_theta
from src.mlb_kalshi.situational import (SituationalWinModel, add_start_lead, exponential_weights,
                                        grouped_counts, pooled_kernels, run_distributions,
                                        simulate_games, smoothed_kernels, step_weights, theta_curve)
from tests.test_model import toy_matrix

STATES = [(1, "top", 0, "", 0, 0), (3, "bottom", 1, "1B|3B", -2, -1), (6, "top", 2, "2B", 1, 1),
          (8, "bottom", 0, "", 3, 3), (9, "bottom", 1, "1B|2B", -1, -1), (9, "top", 0, "", 0, 0),
          (11, "top", 1, "3B", -1, 0), (12, "bottom", 2, "2B", 0, -1)]


def realistic_matrix():
    """Toy chain with walks and singles as well as outs and home runs, so runners and outs mix."""
    M = np.zeros((5, 25, 25))
    for s in range(24):
        outs, mask = divmod(s, 8)
        M[0, s, 24 if outs == 2 else s + 8] += 0.68                           # out, runners hold
        M[1 + bin(mask).count("1"), s, outs * 8] += 0.04                       # home run
        forced = {0: 1, 1: 3, 2: 3, 3: 7, 4: 5, 5: 7, 6: 7, 7: 7}[mask]        # walk
        M[int(mask == 7), s, outs * 8 + forced] += 0.10
        single = 1 | ((mask & 1) << 1)                                        # single: 1st -> 2nd, others score
        M[bin(mask & 6).count("1"), s, outs * 8 + single] += 0.18
    return M


class SituationalTests(unittest.TestCase):
    def setUp(self):
        self.M = realistic_matrix()
        self.RE = run_expectancy(self.M)

    def test_exact_run_distribution_matches_iteration(self):
        R = run_distributions(self.M[None])[0]
        np.testing.assert_allclose(R, run_distribution(self.M), atol=1e-12)

    def test_one_matrix_and_no_fading_is_the_original_model(self):
        kernels = pooled_kernels(self.M)
        for theta in (0.0, 0.13, -0.2):
            old, new = WinModel(self.M, theta, self.RE), SituationalWinModel(kernels, theta, np.ones(10), self.RE)
            self.assertAlmostEqual(new.pregame(), old.pregame(), places=12)
            self.assertAlmostEqual(new.extra_tie, old.extra_tie, places=12)
            for inning, half, outs, bases, d, start_d in STATES:
                self.assertAlmostEqual(new.win_prob(inning, half, outs, bases, d, start_d),
                                       old.win_prob(inning, half, outs, bases, d), places=12)

    def test_equal_teams_without_theta_start_at_one_half(self):
        self.assertAlmostEqual(SituationalWinModel(pooled_kernels(toy_matrix()), 0.0, np.ones(10),
                                                   run_expectancy(toy_matrix())).pregame(), 0.5, places=10)

    def test_lead_group_picks_the_matrix(self):
        # Behind teams never score (every PA an out): the trailing team cannot come back.
        dead = toy_matrix(p_out=1.0)
        kernels = np.stack([np.stack([dead, self.M, self.M])] * 3)        # lead group 0 = behind
        model = SituationalWinModel(kernels, 0.0, np.ones(10), self.RE)
        self.assertAlmostEqual(model.win_prob(9, "bottom", 0, "", -1, -1), 0.0, places=10)
        self.assertAlmostEqual(model.win_prob(5, "top", 0, "", 2, 2), 1.0, places=10)   # away behind to the end
        self.assertGreater(model.win_prob(5, "top", 0, "", 0, 0), 0.0)

    def test_fading_theta_needs_a_larger_start(self):
        kernels = pooled_kernels(self.M)
        flat = theta_curve(kernels, np.ones(10), self.RE)
        fading = theta_curve(kernels, exponential_weights(0.8), self.RE)
        self.assertGreater(solve_theta(0.6, *fading), solve_theta(0.6, *flat))
        np.testing.assert_array_equal(step_weights(0.5), [1, 1, 1, 1, 1, .5, .5, .5, .5, .5])
        # Same first-pitch price, smaller advantage late: a 9th-inning tie is closer to 50/50.
        a = SituationalWinModel(kernels, solve_theta(0.6, *flat), np.ones(10), self.RE)
        b = SituationalWinModel(kernels, solve_theta(0.6, *fading), exponential_weights(0.8), self.RE)
        self.assertAlmostEqual(a.pregame(), b.pregame(), places=3)
        self.assertLess(b.win_prob(9, "top", 0, "", 0, 0), a.win_prob(9, "top", 0, "", 0, 0))

    def test_smoothing_and_grouping(self):
        rows = [{"gamePk": "1", "pa_index": str(i), "inning": "1", "half": "top", "outs": str(i), "bases": "",
                 "score_diff": "0", "next_inning": "1", "next_half": "top", "next_outs": str(i + 1),
                 "next_bases": "", "runs": "0", "terminal": ""} for i in range(3)]
        rows[2]["next_inning"], rows[2]["next_half"] = "1", "bottom"
        C = grouped_counts(add_start_lead(rows))
        self.assertEqual(C[0, 1].sum(), 3)                                # inning 1-3, tied
        self.assertEqual(C.sum(), 3)
        kernels, pooled = smoothed_kernels(C + self.M * 1000, alpha=50)  # every row populated
        np.testing.assert_allclose(kernels.sum(axis=(2, 4))[..., :24], 1, atol=1e-12)

    def test_simulation_agrees_with_recursion(self):
        rng = np.random.default_rng(0)
        model = SituationalWinModel(pooled_kernels(self.M), 0.1, exponential_weights(0.85), self.RE)
        sim = simulate_games(pooled_kernels(self.M), exponential_weights(0.85), self.RE, np.full(40000, 0.1), rng)
        p = (sim["home"] > sim["away"]).mean()
        self.assertLess(abs(p - model.pregame()), 4 * (p * (1 - p) / 40000) ** 0.5)


if __name__ == "__main__":
    unittest.main()

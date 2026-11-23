import unittest
from math import comb

import numpy as np

from src.mlb_kalshi.model import D, END, WinModel, run_distribution, solve_theta, theta_grid


def toy_matrix(p_out=0.7):
    """Every PA is an out (runners stay) or a home run (bases clear, everyone scores)."""
    M = np.zeros((5, 25, 25))
    for s in range(24):
        outs, mask = divmod(s, 8)
        M[0, s, END if outs == 2 else s + 8] = p_out
        M[1 + bin(mask).count("1"), s, outs * 8] = 1 - p_out
    return M


class ModelTests(unittest.TestCase):
    def setUp(self):
        self.M = toy_matrix()
        self.model = WinModel(self.M)

    def test_runs_in_half_inning_match_negative_binomial(self):
        # From 0 outs, empty: k home runs before the 3rd out -> C(k+2, 2) 0.7^3 0.3^k.
        R = run_distribution(self.M)
        expected = [comb(k + 2, 2) * 0.7 ** 3 * 0.3 ** k for k in range(6)]
        np.testing.assert_allclose(R[0, :6], expected, atol=1e-10)
        np.testing.assert_allclose(R[:END].sum(axis=1), 1, atol=1e-9)

    def test_equal_teams_start_at_one_half(self):
        self.assertAlmostEqual(self.model.pregame(), 0.5, places=10)
        self.assertAlmostEqual(self.model.extra_tie, 0.5, places=10)

    def test_endgame_rules(self):
        self.assertEqual(self.model.bottom[9][D + 1], 1.0)                 # home leads: bottom 9 not played
        # Bottom 9, 2 outs, empty, down 1: only a home run ties; then extras are 50/50.
        self.assertAlmostEqual(self.model.win_prob(9, "bottom", 2, "", -1),
                               0.3 * 0.3 + 0.3 * 0.7 * 0.5, places=10)
        self.assertLess(self.model.win_prob(9, "bottom", 2, "", -6), 0.01)

    def test_theta_is_monotone_and_inverts(self):
        thetas, pregame = theta_grid(self.M, lo=-0.3, hi=0.3, n=61)
        self.assertTrue(np.all(np.diff(pregame) > 0))
        theta = solve_theta(0.62, thetas, pregame)
        self.assertGreater(theta, 0)
        self.assertAlmostEqual(WinModel(self.M, theta).pregame(), 0.62, places=3)


if __name__ == "__main__":
    unittest.main()

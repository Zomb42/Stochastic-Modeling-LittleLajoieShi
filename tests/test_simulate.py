import tempfile
import unittest
from pathlib import Path

import numpy as np

from scripts.fit_baselines import export_matrix
from src.mlb_kalshi.metrics import (bootstrap_gap, bootstrap_ratio, disagreement_share, game_bootstrap,
                                    game_weighted_mspe, mean_squared_difference, mspe, per_game_mspe)
from src.mlb_kalshi.model import EMPTY, END, WinModel, counts_from_export, normalize, run_expectancy
from src.mlb_kalshi.path_stats import exact_half_inning, simulated_half_inning
from src.mlb_kalshi.simulate import cumulative, half_innings, win_rate


def toy_matrix(p_out=0.7):
    """Every PA is an out (runners stay) or a home run (bases clear, everyone scores)."""
    M = np.zeros((5, 25, 25))
    for s in range(24):
        outs, mask = divmod(s, 8)
        M[0, s, END if outs == 2 else s + 8] = p_out
        M[1 + bin(mask).count("1"), s, outs * 8] = 1 - p_out
    return M


def triple_matrix(p_out=0.7):
    """Every PA is an out (runners stay) or a triple (every runner scores, batter ends on 3rd)."""
    M = np.zeros((5, 25, 25))
    for s in range(24):
        outs, mask = divmod(s, 8)
        M[0, s, END if outs == 2 else s + 8] = p_out
        M[bin(mask).count("1"), s, outs * 8 + 4] = 1 - p_out
    return M


class PathStatisticTests(unittest.TestCase):
    def test_exact_path_statistics_match_closed_forms(self):
        p = 0.7
        stats = exact_half_inning(triple_matrix(p), EMPTY)
        self.assertAlmostEqual(stats["p_reached_third"], 1 - p ** 3, places=10)
        self.assertAlmostEqual(stats["mean_pas"], 3 / p, places=10)              # 3 outs + expected triples
        # Bases stay empty until the first triple: 1 + p + p^2 PAs on average start with 3rd empty.
        self.assertAlmostEqual(stats["mean_pas_with_runner_on_third"], 3 / p - (1 + p + p ** 2), places=10)

    def test_simulation_matches_exact_path_statistics(self):
        M = triple_matrix()
        exact = exact_half_inning(M, EMPTY)
        sim = simulated_half_inning(half_innings(cumulative(M), np.full(200_000, EMPTY), np.random.default_rng(3)))
        for key in ("mean_runs", "mean_pas", "p_reached_third", "p_runs_0"):
            self.assertAlmostEqual(sim[key], exact[key], delta=0.01, msg=key)

    def test_walk_off_counts_only_the_winning_run_unless_home_run(self):
        M = triple_matrix(p_out=0.0)              # every PA is a triple
        cum = cumulative(M)
        # Runner on 3rd, 0 out, need 1: the triple scores the runner and ends the game with 1 run.
        res = half_innings(cum, np.array([4]), np.random.default_rng(0), need=np.array([1]))
        self.assertTrue(res["walk_off"][0])
        self.assertEqual(res["runs"][0], 1)
        # Home run with the bases loaded while needing 1: all four runs count.
        H = toy_matrix(p_out=0.0)                 # every PA is a home run
        res = half_innings(cumulative(H), np.array([7]), np.random.default_rng(0), need=np.array([1]))
        self.assertEqual(res["runs"][0], 4)

    def test_simulated_win_rate_matches_recursion(self):
        M = toy_matrix()
        RE = run_expectancy(M)
        rng = np.random.default_rng(5)
        for theta, sit in [(0.0, {}), (0.2, {}), (0.0, dict(inning=9, half="bottom", outs=2, home=0, away=1))]:
            exact = WinModel(M, theta, RE).win_prob(sit.get("inning", 1), sit.get("half", "top"),
                                                    sit.get("outs", 0), "", sit.get("home", 0) - sit.get("away", 0))
            p, se = win_rate(M, theta, RE, 40_000, rng, **sit)
            self.assertLess(abs(p - exact), 4 * se + 1e-9, msg=(theta, sit))

    def test_count_export_round_trip(self):
        C = np.round(toy_matrix() * 1000)
        with tempfile.TemporaryDirectory() as folder:
            export_matrix(C, Path(folder), "toy")
            np.testing.assert_array_equal(counts_from_export(Path(folder) / "transitions_with_runs_toy.csv"), C)
        np.testing.assert_allclose(normalize(C), toy_matrix(), atol=1e-12)


class MetricTests(unittest.TestCase):
    def setUp(self):
        rng = np.random.default_rng(1)
        self.games = np.repeat(np.arange(30), rng.integers(5, 40, size=30))
        self.y = rng.integers(0, 2, size=30)[self.games].astype(float)
        self.k = rng.uniform(0.05, 0.95, size=len(self.games))
        self.m = np.clip(self.k + rng.normal(0, 0.05, size=len(self.games)), 0.01, 0.99)

    def test_mspe_definitions(self):
        self.assertAlmostEqual(mspe([0.8, 0.3], [1, 0]), (0.04 + 0.09) / 2)
        # Game weighting: game A has 1 PA with error 0.25, game B has 3 PAs with error 0.
        self.assertAlmostEqual(game_weighted_mspe([0.5, 1, 1, 1], [1, 1, 1, 1], ["A", "B", "B", "B"]), 0.125)
        self.assertEqual(per_game_mspe([0.5, 1, 1, 1], [1, 1, 1, 1], ["A", "B", "B", "B"]), {"A": 0.25, "B": 0.0})

    def test_gap_decomposes_into_distance_and_cross_term(self):
        m, k, y = self.m, self.k, self.y
        gap = mspe(m, y) - mspe(k, y)
        self.assertAlmostEqual(gap, mean_squared_difference(m, k) + 2 * np.mean((m - k) * (k - y)), places=12)

    def test_bootstrap_interval_brackets_the_gap(self):
        err_m, err_k = (self.m - self.y) ** 2, (self.k - self.y) ** 2
        gap, lo, hi = bootstrap_gap(err_m, err_k, game_bootstrap(self.games, n_boot=500))
        self.assertAlmostEqual(gap, mspe(self.m, self.y) - mspe(self.k, self.y), places=12)
        self.assertLess(lo, gap)
        self.assertGreater(hi, gap)

    def test_disagreement_share_sets_the_gap(self):
        # MSPE_m - MSPE_k = MSD * (1 - 2 beta): the model wins exactly when beta > 1/2.
        m, k, y = self.m, self.k, self.y
        beta = disagreement_share(m, k, y)
        gap = mspe(m, y) - mspe(k, y)
        self.assertAlmostEqual(gap, mean_squared_difference(m, k) * (1 - 2 * beta), places=12)
        # beta is the best blend weight: k + beta (m - k) beats nearby weights.
        best = mspe(k + beta * (m - k), y)
        for w in (beta - 0.05, beta + 0.05):
            self.assertLess(best, mspe(k + w * (m - k), y))

    def test_disagreement_share_endpoints(self):
        rng = np.random.default_rng(2)
        k = rng.uniform(0.2, 0.8, size=200_000)
        y = (rng.uniform(size=k.size) < k).astype(float)      # outcomes drawn from Kalshi's price
        self.assertAlmostEqual(disagreement_share(y, k, y), 1.0, places=12)  # model = outcome
        noise = np.clip(k + rng.normal(0, 0.03, size=k.size), 0, 1)  # disagreement unrelated to outcome
        self.assertAlmostEqual(disagreement_share(noise, k, y), 0.0, delta=0.05)

    def test_bootstrap_ratio_on_a_subset(self):
        plan = game_bootstrap(self.games, n_boot=300)
        mask = (self.k > 0.5).astype(float)
        err = (self.m - self.y) ** 2 - (self.k - self.y) ** 2
        est, lo, hi = bootstrap_ratio(err * mask, mask, plan)
        self.assertAlmostEqual(est, err[mask == 1].mean(), places=12)
        self.assertLessEqual(lo, est)
        self.assertGreaterEqual(hi, est)
        d = self.m - self.k
        beta, _, _ = bootstrap_ratio(d * (self.y - self.k), d * d, plan)
        self.assertAlmostEqual(beta, disagreement_share(self.m, self.k, self.y), places=12)


if __name__ == "__main__":
    unittest.main()

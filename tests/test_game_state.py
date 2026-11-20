import unittest

from src.mlb_kalshi.game_state import apply_movements


def movement(player, start, end, out=False, scoring=False):
    return {"movement": {"start": start, "end": end, "isOut": out},
            "details": {"runner": {"id": player}, "isScoringEvent": scoring}}


class GameStateTests(unittest.TestCase):
    def test_runner_scoring_after_intermediate_base_does_not_leave_phantom_runner(self):
        state = {"home": 0, "away": 0, "outs": 1, "bases": {"2B": 11}}
        apply_movements(state, [movement(11, "2B", "3B"), movement(11, "3B", "score", scoring=True),
                                movement(22, None, "2B")], "home")
        self.assertEqual(state, {"home": 1, "away": 0, "outs": 1, "bases": {"2B": 22}})

    def test_double_play_leaves_uninvolved_runner_in_place(self):
        state = {"home": 0, "away": 0, "outs": 0, "bases": {"1B": 11, "2B": 33}}
        apply_movements(state, [movement(11, "1B", None, out=True),
                                movement(22, None, None, out=True)], "away")
        self.assertEqual(state["outs"], 2)
        self.assertEqual(state["bases"], {"2B": 33})

    def test_third_out_force_with_unrecorded_trailing_advance(self):
        state = {"home": 3, "away": 0, "outs": 2, "bases": {"1B": 11, "2B": 22}}
        apply_movements(state, [movement(22, "2B", None, out=True),
                                movement(33, None, "1B")], "away")
        self.assertEqual(state, {"home": 3, "away": 0, "outs": 3, "bases": {}})

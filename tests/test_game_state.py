import unittest

from src.mlb_kalshi.game_state import apply_movements, reconstruct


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


def event(index, second, pitch=False, **extra):
    stamp = f"2025-06-01T00:00:{second:02d}Z"
    return {"index": index, "startTime": stamp, "endTime": stamp, "isPitch": pitch, **extra}


def play(index, events, runners, post, away, end_second):
    return {"about": {"atBatIndex": index, "inning": 10, "halfInning": "top",
                      "endTime": f"2025-06-01T00:00:{end_second:02d}Z"},
            "playEvents": events, "runners": runners, "matchup": post, "count": {"outs": 0},
            "result": {"homeScore": 0, "awayScore": away, "event": "", "description": ""}}


def runner(player, start, end, index, scoring=False):
    return {"movement": {"start": start, "end": end, "isOut": False},
            "details": {"runner": {"id": player}, "isScoringEvent": scoring, "playIndex": index,
                        "event": "Single"}}


class ReconstructTests(unittest.TestCase):
    def test_extra_inning_runner_and_pitchless_intentional_walk(self):
        placed = event(0, 1, details={"eventType": "runner_placed"}, base=2, player={"id": 1})
        walk = play(0, [placed, event(1, 2, details={"eventType": "intent_walk"})],
                    [runner(2, None, "1B", 1)], {"postOnFirst": {}, "postOnSecond": {}}, 0, 3)
        single = play(1, [event(0, 10, pitch=True)],
                      [runner(1, "2B", "score", 0, scoring=True), runner(2, "1B", "2B", 0),
                       runner(3, None, "1B", 0)], {"postOnFirst": {}, "postOnSecond": {}}, 1, 11)
        feed = {"liveData": {"plays": {"allPlays": [walk, single]},
                             "linescore": {"teams": {"home": {"runs": 0}, "away": {"runs": 1}}}}}
        pas = reconstruct(feed)[0]
        self.assertIsNone(pas[0]["anchor_ts"])
        self.assertEqual(pas[0]["before_bases"], "2B")
        self.assertEqual(pas[1]["before_bases"], "1B|2B")
        self.assertEqual(pas[1]["after_away_score"], 1)

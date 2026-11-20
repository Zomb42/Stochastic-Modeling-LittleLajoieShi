import unittest

from src.mlb_kalshi.alignment import align_pa


def candle(ts):
    return {"end_period_ts": ts, "end_period_utc": str(ts), "home_bid": .40,
            "home_ask": .42, "home_mid": .41, "spread": .02}


class AlignmentTests(unittest.TestCase):
    def test_backward_quote_before_previous_play_finished_is_rejected(self):
        pa = {"anchor_ts": 150, "state_ready_ts": 130}
        row = align_pa([pa], [candle(120), candle(180)])[0]
        self.assertEqual(row["quote_end_ts"], 120)
        self.assertTrue(row["age_ok"])
        self.assertFalse(row["same_recorded_state"])
        self.assertFalse(row["eligible"])

    def test_quote_at_anchor_is_excluded_and_safety_lag_changes_selection(self):
        pa = {"anchor_ts": 180, "state_ready_ts": 100}
        row = align_pa([pa], [candle(60), candle(120), candle(180)])[0]
        self.assertEqual(row["quote_end_ts"], 120)
        self.assertTrue(row["eligible"])
        lagged = align_pa([pa], [candle(60), candle(120), candle(180)], lag=60)[0]
        self.assertEqual(lagged["quote_end_ts"], 60)
        self.assertFalse(lagged["same_recorded_state"])


if __name__ == "__main__":
    unittest.main()

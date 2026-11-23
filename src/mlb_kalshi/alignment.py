from bisect import bisect_left

from .kalshi import normalize_candles


def home_candles(raw_candles, ticker, feed):
    """Normalize Kalshi minute candles and express bid/ask/midpoint for the home team."""
    from .collect import canonical_team
    candles = normalize_candles(raw_candles)
    home = feed["gameData"]["teams"]["home"]["abbreviation"]
    home_contract = canonical_team(ticker.rsplit("-", 1)[1]) == home
    for candle in candles:
        bid, ask = candle["yes_bid"], candle["yes_ask"]
        if not home_contract:
            bid, ask = (1 - ask if ask is not None else None, 1 - bid if bid is not None else None)
        candle.update(home_bid=bid, home_ask=ask,
                      home_mid=(bid + ask) / 2 if None not in (bid, ask) else None)
    return candles


def prior_quote(candles, ends, cutoff):
    index = bisect_left(ends, cutoff) - 1
    return candles[index] if index >= 0 else None


def quote_fields(quote):
    if quote is None:
        return {k: None for k in ["quote_end_utc", "quote_end_ts", "home_bid", "home_ask", "home_mid", "spread"]}
    return {"quote_end_utc": quote["end_period_utc"], "quote_end_ts": quote["end_period_ts"],
            "home_bid": quote["home_bid"], "home_ask": quote["home_ask"],
            "home_mid": quote["home_mid"], "spread": quote["spread"]}


def align_pa(pa_rows, candles, lag=0, max_spread=0.05):
    ends = [c["end_period_ts"] for c in candles]
    rows = []
    for pa in pa_rows:
        if pa["anchor_ts"] is None:
            continue
        quote = prior_quote(candles, ends, pa["anchor_ts"] - lag)
        age = pa["anchor_ts"] - quote["end_period_ts"] if quote else None
        fresh = age is not None and lag < age <= lag + 60
        same = quote is not None and (pa["state_ready_ts"] is None or quote["end_period_ts"] >= pa["state_ready_ts"])
        good_spread = quote is not None and quote["spread"] is not None and 0 < quote["spread"] <= max_spread + 1e-9
        row = {**pa, "lag_seconds": lag, **quote_fields(quote), "quote_age_seconds": age,
               "age_ok": fresh, "same_recorded_state": same, "spread_ok": good_spread,
               "eligible": fresh and same and good_spread}
        rows.append(row)
    return rows


def score_windows(scoring, events, candles):
    rows = []
    ends = [c["end_period_ts"] for c in candles]
    for number, episode in enumerate(scoring, 1):
        before = prior_quote(candles, ends, episode["start_ts"])
        for wait in [0, 60, 120]:
            index = bisect_left(ends, episode["end_ts"] + wait)
            after = candles[index] if index < len(candles) else None
            other_changes = sum(e["state_changed"] and e["end_ts"] is not None and
                episode["end_ts"] < e["end_ts"] <= after["end_period_ts"] for e in events) if after else None
            other_scores = sum(episode["end_ts"] < e["end_ts"] <= after["end_period_ts"] for e in scoring) if after else None
            move = after["home_mid"] - before["home_mid"] if before and after else None
            pre_age = episode["start_ts"] - before["end_period_ts"] if before else None
            post_age = after["end_period_ts"] - episode["end_ts"] if after else None
            quote_quality = (before is not None and after is not None and pre_age <= 60
                and post_age <= wait + 60 and 0 < before["spread"] <= .05 + 1e-9
                and 0 < after["spread"] <= .05 + 1e-9)
            rows.append({"episode_number": number, **episode, "post_wait_seconds": wait,
                "pre_quote_utc": before["end_period_utc"] if before else None,
                "post_quote_utc": after["end_period_utc"] if after else None,
                "pre_home_mid": before["home_mid"] if before else None,
                "post_home_mid": after["home_mid"] if after else None,
                "pre_spread": before["spread"] if before else None,
                "post_spread": after["spread"] if after else None,
                "quote_quality_ok": quote_quality,
                "home_mid_change": move, "other_state_changes_before_post_quote": other_changes,
                "other_scoring_episodes_before_post_quote": other_scores,
                "pre_quote_age_to_event_start": pre_age,
                "post_quote_delay_from_event_end": post_age})
    return rows

from collections import defaultdict
from datetime import datetime, timezone

from .kalshi import iso_ts

BASES = ("1B", "2B", "3B")


def stamp(ts):
    return datetime.fromtimestamp(ts, timezone.utc).isoformat()


def apply_movements(state, movements, batting_side):
    """Apply simultaneous movements, collapsing intermediate stops per runner.

    One runner can have 2B->3B and 3B->score records at the same play index.
    Remove all departing runners before placing any arriving runners.
    """
    runners = defaultdict(list)
    for movement in movements:
        runners[movement["details"]["runner"]["id"]].append(movement)
    for runner_id, moves in runners.items():
        occupied = [base for base, player in state["bases"].items() if player == runner_id]
        for base in occupied:
            del state["bases"][base]
        # A pinch runner can replace the recorded identity at the starting base.
        if not occupied:
            state["bases"].pop(moves[0]["movement"]["start"], None)
    # MLB may omit advances by trailing runners when a force out ends the inning.
    inning_ends = state["outs"] + sum(moves[-1]["movement"]["isOut"] for moves in runners.values()) >= 3
    for runner_id, moves in runners.items():
        movement = moves[-1]["movement"]
        destination = movement["end"]
        if movement["isOut"]:
            state["outs"] += 1
        elif destination in BASES and not inning_ends:
            if destination in state["bases"]:
                raise ValueError(f"Two runners occupy {destination}")
            state["bases"][destination] = runner_id
        if any(m["details"]["isScoringEvent"] and not m["movement"]["isOut"] for m in moves):
            state[batting_side] += 1
    if state["outs"] >= 3:
        state["bases"].clear()


def snapshot(state):
    return {"home_score": state["home"], "away_score": state["away"], "outs": state["outs"],
            "bases": "|".join(base for base in BASES if base in state["bases"])}


def reconstruct(feed):
    plays = feed["liveData"]["plays"]["allPlays"]
    state = {"home": 0, "away": 0, "outs": 0, "bases": {}}
    half, previous_end = None, None
    pa_rows, event_rows, scoring, problems = [], [], [], []
    for play in plays:
        about = play["about"]
        pa_index = about["atBatIndex"]
        current_half = (about["inning"], about["halfInning"])
        side = "away" if current_half[1] == "top" else "home"
        if half != current_half:
            half = current_half
            state["outs"], state["bases"] = 0, {}
        movements = defaultdict(list)
        for runner in play["runners"]:
            movements[runner["details"]["playIndex"]].append(runner)
        events = sorted(play["playEvents"], key=lambda e: e["index"])
        if set(movements) - {e["index"] for e in events}:
            raise ValueError(f"Runner movement has no event in PA {pa_index}")
        anchor, pre_state, ready = None, None, previous_end
        for event in events:
            start = iso_ts(event["startTime"]) if event.get("startTime") else None
            end = iso_ts(event["endTime"]) if event.get("endTime") else start
            before = snapshot(state)
            if event.get("isPitch") and anchor is None:
                if start is None:
                    raise ValueError("First pitch lacks timestamp")
                anchor, pre_state = start, before.copy()
                if ready is not None and ready > anchor:
                    problems.append({"pa_index": pa_index, "kind": "state_ready_after_first_pitch",
                                     "seconds": ready - anchor})
            if event.get("details", {}).get("eventType") == "runner_placed":
                # Extra-inning automatic runner: recorded as an event, not as a runner movement.
                base = f"{event['base']}B"
                if base in state["bases"]:
                    raise ValueError(f"Placed runner finds {base} occupied in PA {pa_index}")
                state["bases"][base] = event["player"]["id"]
            apply_movements(state, movements[event["index"]], side)
            after = snapshot(state)
            changed = before != after
            if changed and end is None:
                raise ValueError("State-changing event lacks a timestamp")
            if changed and anchor is None:
                ready = max(ready or end, end)
            event_rows.append({"pa_index": pa_index, "event_index": event["index"],
                "inning": half[0], "half": half[1], "is_pitch": bool(event.get("isPitch")),
                "start_ts": start, "end_ts": end, "state_changed": changed,
                **{"before_" + k: v for k, v in before.items()},
                **{"after_" + k: v for k, v in after.items()}})
            runs = after[side + "_score"] - before[side + "_score"]
            if runs:
                scoring.append({"pa_index": pa_index, "event_index": event["index"],
                    "inning": half[0], "half": half[1], "scoring_side": side, "runs": runs,
                    "event": "; ".join(dict.fromkeys(r["details"]["event"] for r in movements[event["index"]]
                                                       if r["details"]["isScoringEvent"])),
                    "start_ts": start, "end_ts": end, "event_start_utc": stamp(start),
                    "event_end_utc": stamp(end), "home_score_after": state["home"],
                    "away_score_after": state["away"],
                    "pa_scoring_flag": about.get("isScoringPlay", False)})

        if anchor is None and events:
            # No pitch (e.g. automatic intentional walk): start from the state before the final event.
            pre_state = {k[len("before_"):]: v for k, v in event_rows[-1].items() if k.startswith("before_")}
        expected_bases = {base for key, base in [("postOnFirst", "1B"), ("postOnSecond", "2B"),
                                                ("postOnThird", "3B")] if key in play["matchup"]}
        if set(state["bases"]) != expected_bases:
            raise ValueError(f"Base reconstruction differs from MLB in PA {pa_index}")
        if state["outs"] != play["count"]["outs"]:
            raise ValueError(f"Out reconstruction differs from MLB in PA {pa_index}")
        if (state["home"], state["away"]) != (play["result"]["homeScore"], play["result"]["awayScore"]):
            raise ValueError(f"Score reconstruction differs from MLB in PA {pa_index}")
        end = iso_ts(about["endTime"])
        if anchor is None:
            problems.append({"pa_index": pa_index, "kind": "no_pitch_anchor"})
        if anchor is not None and end < anchor:
            raise ValueError("PA ends before its first pitch")
        if previous_end is not None and anchor is not None and anchor < previous_end:
            problems.append({"pa_index": pa_index, "kind": "overlapping_pa_timestamps",
                             "seconds": previous_end - anchor})
        pa_rows.append({"pa_index": pa_index, "inning": half[0], "half": half[1],
            "anchor_ts": anchor, "first_pitch_utc": stamp(anchor) if anchor else None,
            "pa_end_ts": end, "pa_end_utc": stamp(end), "state_ready_ts": ready,
            "previous_pa_end_ts": previous_end,
            **{"before_" + k: v for k, v in (pre_state or {}).items()},
            **{"after_" + k: v for k, v in snapshot(state).items()},
            "result_after": play["result"]["event"], "description_after": play["result"].get("description")})
        previous_end = end
    final = feed["liveData"]["linescore"]["teams"]
    if "runs" not in final["home"] or "runs" not in final["away"]:
        raise ValueError("Feed has no final score")
    if (state["home"], state["away"]) != (final["home"]["runs"], final["away"]["runs"]):
        raise ValueError("Reconstruction differs from final linescore")
    return pa_rows, event_rows, scoring, problems

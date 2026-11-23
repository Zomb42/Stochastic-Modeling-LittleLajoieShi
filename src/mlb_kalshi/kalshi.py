"""Kalshi market data helpers for the MLB collector and audit."""

import csv
import json
import statistics
import time
from datetime import datetime, timezone
from http.client import IncompleteRead
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

BASE = "https://external-api.kalshi.com/trade-api/v2"


def download(url):
    for attempt in range(5):
        try:
            request = Request(url, headers={"User-Agent": "MLB-academic-data-probe/1.0"})
            with urlopen(request, timeout=60) as response:
                return response.read()
        except HTTPError as error:
            if error.code not in (429, 500, 502, 503, 504) or attempt == 4:
                raise
            time.sleep(min(float(error.headers.get("Retry-After", 2 ** attempt)), 30))
        except (IncompleteRead, URLError, TimeoutError, ConnectionError):
            # Dropped connections are transient; HTTPError (a URLError subclass) is handled above.
            if attempt == 4:
                raise
            time.sleep(2 ** attempt)


def save_json(path, data):
    path.write_text(json.dumps(data, indent=2) + "\n")


def iso_ts(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()


def utc_iso(value):
    return datetime.fromtimestamp(value, timezone.utc).isoformat()


def write_csv(path, rows, columns):
    with path.open("w", newline="", encoding="utf-8") as output:
        writer = csv.DictWriter(output, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def candle_price(candle, group, field="close"):
    values = candle.get(group) or {}
    # Both representations are dollar probabilities, not integer cents.
    value = values.get(field + "_dollars", values.get(field))
    return float(value) if value is not None else None


def normalize_candles(candles):
    rows = []
    for candle in sorted(candles, key=lambda c: c["end_period_ts"]):
        bid, ask = candle_price(candle, "yes_bid"), candle_price(candle, "yes_ask")
        rows.append({
            "end_period_ts": candle["end_period_ts"],
            "end_period_utc": utc_iso(candle["end_period_ts"]),
            "yes_bid": bid, "yes_ask": ask,
            "midpoint": (bid + ask) / 2 if bid is not None and ask is not None else None,
            "spread": ask - bid if bid is not None and ask is not None else None,
            "trade_close": candle_price(candle, "price"),
            "volume": candle.get("volume_fp", candle.get("volume")),
            "open_interest": candle.get("open_interest_fp", candle.get("open_interest")),
        })
    return rows


def candle_summary(rows):
    spreads = [r["spread"] for r in rows if r["spread"] is not None]
    return {
        "rows": len(rows),
        "first_end_utc": rows[0]["end_period_utc"] if rows else None,
        "last_end_utc": rows[-1]["end_period_utc"] if rows else None,
        "gaps_over_60_seconds": sum(b["end_period_ts"] - a["end_period_ts"] > 60
                                    for a, b in zip(rows, rows[1:])),
        "rows_with_quotes": len(spreads),
        "median_spread": statistics.median(spreads) if spreads else None,
        "min_spread": min(spreads) if spreads else None,
        "max_spread": max(spreads) if spreads else None,
    }

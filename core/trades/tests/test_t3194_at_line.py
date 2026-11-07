"""T-3194: the at-the-line fact on a stop event: information only, mirrored for puts, values in config, never "add" or a size.
Fails on the old code (no module, no fact on the alert). Mocked bars, fixed clock; no Kite, no orders."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import httpx

from trades import at_line
from trades.tests.test_owner_5nov_plan_restart import stopped
from trades.tests.test_owner_5nov_targets_extend import env  # noqa: F401  (LadderUp fixture)

IST = timezone(timedelta(hours=5, minutes=30))
CFG = {"band_atr": 0.5, "trend_lookback_bars": 5.0, "ema_fast": 20.0, "ema_slow": 50.0, "atr_period": 14.0,
       "history_days_5m": 12.0, "history_days_15m": 30.0, "read_timeout_seconds": 2.0, "measured_words": "Measured words."}


def trend(step=1.0, n=120, start=1000.0):
    """A steady trend: closes move ``step`` a bar, each bar 4 wide."""
    closes = [start + step * i for i in range(n)]
    return [(c + 2.0, c - 2.0, c) for c in closes]


def line_of(bars):
    from shared.contracts import indicators
    return indicators.ema([b[2] for b in bars], 20)[-1]


def test_at_the_line_in_a_rising_trend_names_the_line_and_says_not_a_reason_to_hold():
    bars = trend()
    fact = at_line.fact("M&M", line_of(bars) + 0.5, 1, {"5m": bars, "15m": []}, CFG)
    assert fact["timeframe"] == "5m" and fact["trend"] == "rising" and fact["status"] == "UNCALIBRATED"
    assert f"{fact['line']:,.2f}" in fact["text"] and "5-minute 20 EMA" in fact["text"]
    assert "Measured words." in fact["text"] and fact["text"].endswith("This is not a reason to hold.")


def test_away_from_the_line_or_against_the_trend_is_no_fact():
    bars = trend()
    assert at_line.fact("M&M", line_of(bars) + 40.0, 1, {"5m": bars}, CFG) is None   # far above the band
    assert at_line.fact("M&M", line_of(bars), -1, {"5m": bars}, CFG) is None          # a put in a rising trend
    falling = trend(step=-1.0, start=2000.0)
    assert at_line.fact("M&M", line_of(falling), 1, {"5m": falling}, CFG) is None


def test_mirrored_for_a_put_and_a_sold_call():
    falling = trend(step=-1.0, start=2000.0)
    fact = at_line.fact("ADANIPORTS", line_of(falling), -1, {"15m": falling}, CFG)
    assert fact["trend"] == "falling" and "15-minute" in fact["text"]
    assert at_line.direction_of({"side": "BUY", "option_type": "CE"}) == 1
    assert at_line.direction_of({"side": "BUY", "option_type": "PE"}) == -1
    assert at_line.direction_of({"side": "SELL", "option_type": "CE"}) == -1
    assert at_line.direction_of({"side": "SELL", "option_type": "PE"}) == 1
    assert at_line.direction_of({"side": "BUY"}) == 1                                 # a long future


def test_too_few_bars_or_no_config_is_no_fact():
    assert at_line.fact("M&M", 1000.0, 1, {"5m": trend(n=30)}, CFG) is None
    assert at_line.fact("M&M", 1000.0, 1, {"5m": trend()}, None) is None
    assert at_line.fact("M&M", None, 1, {"5m": trend()}, CFG) is None


def test_committed_words_quote_the_measures_and_never_size_or_add():
    cfg = at_line.load_config()
    assert cfg is not None and cfg["band_atr"] == 0.5
    words = cfg["measured_words"]
    assert "10 of 20" in words and "11 of 88" in words and "random time" in words
    for bad in (" add ", " adding ", " size ", " lots ", " buy "):
        assert bad not in f" {words.lower()} "


def test_the_stop_alert_carries_the_fact_and_a_failed_read_never_holds_it(env):
    tracker, up = env

    async def fact(_client, _pos, _now):
        return {"timeframe": "5m", "line": 3233.0, "text": "M&M 3,233.50 is at its 5-minute 20 EMA 3,233.00. This is not a reason to hold."}
    tracker._at_line = fact
    stopped(tracker, up)
    with tracker.repo.connect() as conn:
        [payload] = [json.loads(r[0]) for r in conn.execute("SELECT payload FROM personal_events WHERE type='TRAILING_STOP_HIT'")]
    assert payload["at_the_line"]["line"] == 3233.0 and "not a reason to hold" in payload["message"]


def test_a_stop_with_no_bars_still_fires(env):
    tracker, up = env
    view = stopped(tracker, up)                                  # market-data answers 404: no fact, the same stop
    assert "EMA" not in [e for e in view["events"] if e["type"] == "TRAILING_STOP_HIT"][0].get("message", "")


def test_line_bars_keeps_closed_bars_and_one_read_per_closed_bar(env):
    tracker, _ = env
    now = datetime(2026, 11, 6, 10, 2, tzinfo=IST)
    calls = []

    def handler(request):
        calls.append(request.url.path)
        return httpx.Response(200, json={"candles": [["2026-11-06T09:55:00+05:30", 1, 3, 1, 2, 9],
                                                     ["2026-11-06T10:00:00+05:30", 2, 4, 2, 3, 9]]})

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            first = await tracker._line_bars(client, 7, "5m", now, CFG)
            again = await tracker._line_bars(client, 7, "5m", now + timedelta(seconds=30), CFG)
            return first, again
    import asyncio
    first, again = asyncio.run(go())
    assert first == again == [(3.0, 1.0, 2.0)]                   # the forming 10:00 bar is left out
    assert calls == ["/api/market/historical/7/5minute"]

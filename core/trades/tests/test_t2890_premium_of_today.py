"""T-2890 (live 5 Nov 2026 09:15:00 IST, BANKNIFTY NOV 55700 CE carried from 4 Nov): an opening STOP_NEAR judged
"BANKNIFTY 55,381.65 / premium 848.4", the previous session's values. T-2844 stopped the Tracker's own price alerts on
such a price (the underlying quote re-read when stale or of before the open; no price alert until the premium is a trade
of today). What was left: the price block every other reader follows (position_price ``stale``: the Desk, the ideas
service's monitor rows and their early-exit warnings, monitor quote_stale) still called that premium fresh, so a
price-based warning outside the Tracker could still judge it. Now, in the session, a premium that is no trade of today
(the one test, ``_premium_today``) is stale for every reader, and the first trade of today is fresh again.
Fixed clock, mocked server, SIMULATED positions. Each test fails on the old code."""
from __future__ import annotations

import asyncio
from datetime import timedelta

from trades.tests.test_t2844_open_alerts import DAY2_OPEN, carried, tick
from trades.tests.test_t400_alerts import NOW, env, open_b, poll, row  # noqa: F401


def price_of(tracker, at):
    return tracker.live_prices(at)["items"][0]


def test_the_first_tick_repeating_yesterdays_trade_is_stale_for_every_reader_until_a_trade_of_today(env):
    tracker, up = env
    carried(up, ltp=121.5)
    poll(tracker, up, NOW)
    poll(tracker, up, DAY2_OPEN - timedelta(seconds=10))
    up.clock = DAY2_OPEN
    yesterday = NOW.replace(hour=15, minute=29)
    asyncio.run(tracker.on_ticks(tick(95.0, DAY2_OPEN, yesterday), DAY2_OPEN + timedelta(milliseconds=300)))
    assert "STOP_HIT" not in up.types()                                   # T-2844: no Tracker alert
    old = price_of(tracker, DAY2_OPEN + timedelta(seconds=1))
    assert old["ltp"] == 95.0 and old["stale"] is True                    # old: False (a fresh-looking premium)
    first = DAY2_OPEN + timedelta(seconds=2)
    asyncio.run(tracker.on_ticks(tick(150.0, first, first), first + timedelta(milliseconds=200)))
    fresh = price_of(tracker, first + timedelta(seconds=1))
    assert fresh["ltp"] == 150.0 and fresh["stale"] is False              # the first trade of today decides


def test_a_rest_price_equal_to_the_previous_close_is_stale_and_a_new_one_is_not(env):
    tracker, up = env
    open_b(up, ltp=121.5)
    poll(tracker, up, NOW)
    up.rows = [{**row(65, 160.0), "close_price": 160.0}]
    poll(tracker, up, NOW + timedelta(minutes=1))
    assert price_of(tracker, NOW + timedelta(minutes=1, seconds=1))["stale"] is True    # old: False
    up.rows = [{**row(65, 160.5), "close_price": 160.0}]
    poll(tracker, up, NOW + timedelta(minutes=2))
    assert price_of(tracker, NOW + timedelta(minutes=2, seconds=1))["stale"] is False

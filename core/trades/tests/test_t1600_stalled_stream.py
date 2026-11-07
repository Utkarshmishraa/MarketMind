"""T-1600: a contract whose ticks stop while the socket stays up is no longer "live" within 5 s; the stop checks fall
back to the REST positions price at once instead of trusting the frozen tick for the whole 30 s quote age."""
from __future__ import annotations

from datetime import timedelta

from trades import live_ticks, personal_trades
from trades.live_ticks import REST_SOURCE, WS_LAST_SOURCE, WS_SOURCE, LiveTick
from trades.price_freshness import TICK_SILENT_AFTER_SECONDS, tick_is_live

try:
    from .test_live_ticks import HEARTBEAT, connected_feed, tick_payload
    from .test_personal_trades import NOW, run, setup, sync, types   # noqa: F401 - the shared fixture
except ImportError:                                                   # pragma: no cover
    from test_live_ticks import HEARTBEAT, connected_feed, tick_payload
    from test_personal_trades import NOW, run, setup, sync, types   # noqa: F401


def test_silence_bound_is_five_seconds_and_inside_the_quote_age():
    assert TICK_SILENT_AFTER_SECONDS == 5.0
    assert TICK_SILENT_AFTER_SECONDS < personal_trades.PersonalConfig().quote_max_age_seconds


def test_rule_measures_silence_on_the_engine_receive_time():
    now = NOW + timedelta(minutes=1)
    assert tick_is_live(now - timedelta(seconds=4), now - timedelta(seconds=4), now, 30)
    assert not tick_is_live(now - timedelta(seconds=6), now - timedelta(seconds=6), now, 30)   # was live until 30 s
    # a lagging exchange clock is not silence: received just now, exchange time 12 s ago, still live
    assert tick_is_live(now - timedelta(seconds=12), now - timedelta(milliseconds=200), now, 30)
    assert not tick_is_live(now - timedelta(seconds=31), now, now, 30)                          # quote age unchanged
    assert not tick_is_live(now - timedelta(seconds=2), now - timedelta(seconds=2), now, 1)     # never above the age


def test_stalled_contract_is_not_live_after_five_seconds_and_rest_reads_come_back(setup):
    tracker, upstream, _ = setup
    run(sync(upstream, tracker, NOW))
    tracker.feed = connected_feed()
    at = NOW + timedelta(seconds=5)
    run(tracker.on_ticks(tracker.feed.apply(tick_payload(1, 53.0, at)), now=at))
    tracker.feed.apply({**HEARTBEAT, "subscribed": [1]})                 # socket up, token listed, no more ticks
    assert tracker.live_tick(1, at + timedelta(seconds=4)) is not None
    assert tracker.prices_need_rest(at + timedelta(seconds=4)) is False
    assert tracker.live_tick(1, at + timedelta(seconds=5.5)) is None      # silent: no longer the live price
    assert tracker.prices_need_rest(at + timedelta(seconds=5.5)) is True  # the 3 s positions read is back


def test_stalled_contract_stop_fires_on_rest_within_the_quote_age(setup):
    """Before: the frozen 53.0 tick stayed the live price for 30 s, so a REST price through the stop (41.0) read 6 s
    later was overwritten by the tick and STOP_HIT waited for the quote age to run out."""
    tracker, upstream, _ = setup
    run(sync(upstream, tracker, NOW))                                    # stop 42
    tracker.feed = connected_feed()
    at = NOW + timedelta(seconds=5)
    run(tracker.on_ticks(tracker.feed.apply(tick_payload(1, 53.0, at)), now=at))
    tracker.feed.apply({**HEARTBEAT, "subscribed": [1]})
    upstream.ltp = 41.0                                                  # the market went through the stop
    later = at + timedelta(seconds=6)
    upstream.quote = {"leg": {"bidprice": 40.5, "askPrice": 41.0}, "timestamp": later.isoformat()}   # T-3194: a quote agrees
    run(sync(upstream, tracker, later))
    view = tracker.positions(later)["items"][0]
    assert view["ltp"] == view["price"]["ltp"] == 41.0 and view["price"]["source"] == REST_SOURCE
    assert "STOP_HIT" in types(tracker)


def test_quiet_contract_keeps_its_last_tick_while_rest_agrees(setup):
    tracker, upstream, _ = setup
    run(sync(upstream, tracker, NOW))
    tracker.feed = connected_feed()
    at = NOW + timedelta(seconds=5)
    run(tracker.on_ticks(tracker.feed.apply(tick_payload(1, 53.0, at)), now=at))
    tracker.feed.apply({**HEARTBEAT, "subscribed": [1]})
    upstream.ltp = 53.0                                                  # no trade since: REST agrees with the tick
    later = at + timedelta(seconds=6)
    run(sync(upstream, tracker, later))
    view = tracker.positions(later)["items"][0]
    assert view["ltp"] == 53.0 and view["price"]["source"] == WS_LAST_SOURCE
    assert "STOP_HIT" not in types(tracker)


def test_a_ticking_contract_stays_live():
    class T(live_ticks.LivePriceMixin):
        cfg = personal_trades.PersonalConfig()
    t = T()
    t.feed = connected_feed((5,))
    now = NOW + timedelta(minutes=1)
    t.feed.latest[5] = LiveTick(5, 10.0, now - timedelta(seconds=1), now - timedelta(seconds=1), "KITE_EXCHANGE_TIME")
    assert t.live_tick(5, now) is not None
    assert t.position_price({"instrument_token": 5}, now)["source"] == WS_SOURCE

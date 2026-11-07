"""T-3194: stops read on believable prices. FORCEMOT 18250 CE 6 Nov: a stop from a REST read of 894.40 ten seconds after a
tick at 1,057, and one from a single print of 25 quantity; BANKNIFTY 58000 CE and NIFTY 24800 CE at 09:15. Mocked server,
fixed clock, the stored figures as SIMULATED prices; no Kite, no orders. Each sequence fails on the old code (any read
through the stop raised the stop)."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import httpx

from trades import stop_read
from trades.live_ticks import REST_SOURCE, WS_SOURCE

try:
    from .test_live_ticks import HEARTBEAT, connected_feed, tick_payload
    from .test_personal_trades import NOW, run, setup, sync, types   # noqa: F401 - the shared fixture
except ImportError:                                                   # pragma: no cover
    from test_live_ticks import HEARTBEAT, connected_feed, tick_payload
    from test_personal_trades import NOW, run, setup, sync, types   # noqa: F401

UTC = timezone.utc
IST = timezone(timedelta(hours=5, minutes=30))
CFG = {"confirm_prints": 2.0, "stale_trade_seconds": 60.0, "book_max_age_seconds": 30.0, "opening_wait_seconds": 60.0,
       "quote_retry_seconds": 15.0}
T = datetime(2026, 11, 6, 12, 44, 32, tzinfo=IST)


def leg(**over):
    return {"ltp": 889.75, "price_source": WS_SOURCE, "price_traded_at": T.isoformat(), "book": None, "last_tick": None,
            "side": "BUY", **over}


def book(bid=None, ask=None, at=T, volume=None, previous=None):
    return {"bid": bid, "ask": ask, "at": at.isoformat(), "volume": volume, "previous_volume": previous}


def test_one_print_through_the_stop_is_not_a_stop_and_says_so():
    """FORCEMOT 12:44: one print of 25 quantity took it 985 -> 889.75; the book stood above the stop."""
    pos = leg(book=book(bid=930.0, volume=1050, previous=1025))
    read = stop_read.judge(pos, 900.0, 1, T, CFG)
    assert not read.hit                                                 # old: TRAILING_STOP_HIT at once
    assert "one trade at ₹889.75 on 25 quantity" in read.doubt and "best bid ₹930" in read.doubt


def test_a_trade_back_above_clears_the_count_and_the_second_real_trade_in_a_row_fires():
    pos = leg(book=book(bid=930.0))
    assert not stop_read.judge(pos, 900.0, 1, T, CFG).hit
    back = T + timedelta(minutes=6)
    pos.update(ltp=934.25, price_traded_at=back.isoformat())            # stored: 934.25 next
    assert not stop_read.judge(pos, 900.0, 1, back, CFG).doubt
    first = back + timedelta(minutes=1)
    pos.update(ltp=895.45, price_traded_at=first.isoformat(), book=book(bid=905.0, at=first))
    assert not stop_read.judge(pos, 900.0, 1, first, CFG).hit           # the count began again
    second = first + timedelta(minutes=30)
    pos.update(ltp=870.4, price_traded_at=second.isoformat(), book=book(bid=905.0, at=second))
    read = stop_read.judge(pos, 900.0, 1, second, CFG)
    assert read.hit and read.basis == "2 trades in a row through it"    # never silence on a real stop


def test_the_best_bid_through_the_stop_is_the_stop_at_once():
    read = stop_read.judge(leg(book=book(bid=880.0)), 900.0, 1, T, CFG)
    assert read.hit and "best bid ₹880" in read.basis


def test_an_old_print_never_fires_and_a_stale_book_is_not_read():
    """A zero-volume candle or a repeated packet carries an old price: the last trade's own age decides."""
    old = T - timedelta(minutes=41)
    read = stop_read.judge(leg(ltp=894.4, price_traded_at=old.isoformat(), book=book(bid=1030.0)), 900.0, 1, T, CFG)
    assert not read.hit and "is 41 min old" in read.doubt and "best bid ₹1,030" in read.doubt
    stale = book(bid=880.0, at=T - timedelta(seconds=31))
    read = stop_read.judge(leg(ltp=894.4, price_traded_at=old.isoformat(), book=stale), 900.0, 1, T, CFG)
    assert not read.hit and "no fresh best bid" in read.doubt


def test_a_short_reads_its_best_ask_mirrored():
    pos = {"ltp": 110.0, "price_source": WS_SOURCE, "price_traded_at": T.isoformat(), "book": book(ask=104.0)}
    assert not stop_read.judge(pos, 105.0, -1, T, CFG).hit              # one print; the ask is under the stop
    pos = {"ltp": 110.0, "price_source": WS_SOURCE, "price_traded_at": T.isoformat(), "book": book(ask=106.0)}
    assert stop_read.judge(pos, 105.0, -1, T, CFG).hit                  # the ask is through it


def test_the_opening_wait_is_quiet_and_a_real_stop_fires_when_it_ends():
    """BANKNIFTY 58000 CE 6 Nov: stored best bid 435.45 at 09:15, stop 473.2, best bid 526.25 at 09:16."""
    opened = datetime(2026, 11, 6, 9, 15, tzinfo=IST)
    ends = stop_read.opening_end(opened, CFG)
    at = opened + timedelta(seconds=2)
    pos = leg(ltp=458.1, price_traded_at=at.isoformat(), book=book(bid=435.45, at=at))
    read = stop_read.judge(pos, 473.2, 1, at, CFG, ends)
    assert not read.hit and read.quiet and "read again at 09:16:00" in read.doubt   # old: siren at 09:15:02
    later = opened + timedelta(seconds=62)
    pos.update(ltp=528.45, price_traded_at=later.isoformat(), book=book(bid=526.25, at=later))
    assert not stop_read.judge(pos, 473.2, 1, later, CFG, ends).doubt   # back above: nothing to say
    pos.update(ltp=440.0, book=book(bid=436.0, at=later))
    assert stop_read.judge(pos, 473.2, 1, later, CFG, ends).hit         # a gap that holds: the stop, a minute late


def test_a_packet_with_no_trade_time_and_no_book_keeps_firing():
    assert stop_read.judge(leg(price_traded_at=None), 900.0, 1, T, CFG).hit


def test_no_config_means_every_read_through_fires(tmp_path):
    bad = tmp_path / "ideas.yaml"
    bad.write_text("exits:\n  stop_read:\n    confirm_prints: 0\n", encoding="utf-8")
    assert stop_read.load_config(bad) is None
    assert stop_read.judge(leg(), 900.0, 1, T, None).hit


def test_the_committed_values_load():
    cfg = stop_read.load_config()
    assert cfg is not None and set(cfg) == set(CFG)


# ── the REST read against the stream ──
def rest_leg(**over):
    return leg(ltp=894.4, price_source=REST_SOURCE, price_traded_at=None,
               last_tick={"ltp": 1057.0, "at": (T - timedelta(seconds=10)).isoformat(), "traded": None}, **over)


def test_a_rest_read_that_disagrees_with_the_stream_asks_one_quote_then_doubts():
    """FORCEMOT 14:46: REST 894.40 ten seconds after a tick at 1,057."""
    pos = rest_leg()
    read = stop_read.judge(pos, 900.0, 1, T, CFG)
    assert not read.hit and read.ask_quote                              # old: TRAILING_STOP_HIT
    assert "positions read says ₹894.40" in read.doubt and "last stream trade was ₹1,057" in read.doubt
    assert not stop_read.judge(pos, 900.0, 1, T + timedelta(seconds=5), CFG).ask_quote   # at most every 15 s
    assert stop_read.judge(pos, 900.0, 1, T + timedelta(seconds=16), CFG).ask_quote


def test_the_quote_settles_a_disagreement_both_ways():
    fresh = {"bid": 880.0, "ask": 890.0, "at": T.isoformat()}
    read = stop_read.judge(rest_leg(), 900.0, 1, T, CFG, None, fresh)
    assert read.hit and "a Kite quote: best bid ₹880" in read.basis     # a frozen tick never hides a real stop (T-1600)
    assert not stop_read.judge(rest_leg(), 900.0, 1, T, CFG, None, {**fresh, "bid": 1040.0}).hit


def test_rest_with_no_stream_trade_today_stands():
    pos = leg(ltp=894.4, price_source=REST_SOURCE, price_traded_at=None)
    assert stop_read.judge(pos, 900.0, 1, T, CFG).hit


def test_quote_body_needs_a_time_and_a_leg():
    assert stop_read.quote_body({"leg": {"bidprice": 1.0}}) is None and stop_read.quote_body([]) is None
    assert stop_read.quote_body({"leg": {"bidprice": 1.5, "askPrice": 2.0}, "timestamp": "2026-11-06T14:46:00+05:30"}) == {
        "bid": 1.5, "ask": 2.0, "at": "2026-11-06T14:46:00+05:30"}


# ── through the Tracker ──
def payloads(tracker, kind):
    with tracker.repo.connect() as conn:
        return [json.loads(r[0]) for r in conn.execute("SELECT payload FROM personal_events WHERE type=?", (kind,))]


def test_forcemot_sequence_a_lagging_rest_read_raises_doubt_once_and_no_stop(setup):
    tracker, upstream, _ = setup
    run(sync(upstream, tracker, NOW))                                    # stop 42
    tracker.feed = connected_feed()
    at = NOW + timedelta(seconds=5)
    run(tracker.on_ticks(tracker.feed.apply(tick_payload(1, 53.0, at)), now=at))
    tracker.feed.apply({**HEARTBEAT, "subscribed": [1]})
    upstream.ltp = 41.0                                                  # Kite's positions read lags below the stop
    run(sync(upstream, tracker, at + timedelta(seconds=10)))
    run(sync(upstream, tracker, at + timedelta(seconds=13)))
    assert "STOP_HIT" not in types(tracker)                              # old: STOP_HIT on 41.0
    [doubt] = payloads(tracker, stop_read.STOP_PRICE_DOUBT)              # once
    assert "Price not believable" in doubt["message"] and doubt["price_read"]["last_trade"] == 53.0


def test_a_tick_in_the_opening_minute_waits_through_the_tracker(setup):
    tracker, upstream, _ = setup
    run(sync(upstream, tracker, NOW))
    tracker.feed = connected_feed()
    opened = tracker._session_open_at(NOW)
    at = opened + timedelta(seconds=2)
    tracker._session_open_at = lambda now: opened
    payload = tick_payload(1, 41.0, at)
    run(tracker.on_ticks(tracker.feed.apply(payload), now=at))
    assert "STOP_HIT" not in types(tracker)                              # old: the stop at the first tick
    later = opened + timedelta(seconds=61)
    run(tracker.on_ticks(tracker.feed.apply(tick_payload(1, 41.0, later)), now=later))
    assert "STOP_HIT" in types(tracker)


def test_tick_row_carries_the_book_and_the_trade_size():
    from trades.live_ticks import _book_of, parse_ticks
    at = NOW.isoformat()
    row = {"ltp": 889.75, "recv_ts": at, "exchange_ts": at, "last_trade_ts": at, "bid": 930.0, "ask": 985.0, "volume": 1050}
    tick = parse_ticks({"ticks": {"7": row}})[7]
    assert (tick.bid, tick.ask, tick.volume) == (930.0, 985.0, 1050.0)   # old: dropped at the parse
    out = _book_of(tick, {"volume": 1025})
    assert out["previous_volume"] == 1025 and out["bid"] == 930.0


def test_stop_quote_reads_market_data(setup):
    tracker, _, _ = setup
    seen = []

    def handler(request):
        seen.append(request.url.path)
        return httpx.Response(200, json={"leg": {"bidprice": 40.0, "askPrice": 41.0}, "timestamp": NOW.isoformat()})

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await tracker._stop_quote(client, {"kind": "OPTION", "tradingsymbol": "M&M26NOV3150CE"})
    assert run(go())["bid"] == 40.0
    assert seen == ["/api/market/option-quote/M%26M26NOV3150CE"] or seen == ["/api/market/option-quote/M&M26NOV3150CE"]

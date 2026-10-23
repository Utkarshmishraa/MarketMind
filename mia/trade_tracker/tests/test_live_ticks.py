"""Live position prices (8 Oct 2026, "position prices lag; alerts late"): a Kite tick through the signal engine's
stream is the price of an open position; stop/target are checked on the tick; REST stays the honest, labelled fallback."""
from __future__ import annotations

import asyncio
import json
import time
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from trade_tracker import live_ticks, personal_trades
from trade_tracker.live_ticks import REST_SOURCE, WS_SOURCE, LiveTick, TickFeed

try:
    from .test_personal_trades import NOW, Upstream, run, setup, sync, types   # noqa: F401 - the shared fixture
except ImportError:                                                             # pragma: no cover
    from test_personal_trades import NOW, Upstream, run, setup, sync, types   # noqa: F401

UTC = timezone.utc


def test_docker_internal_service_dns_is_allowlisted_only_on_private_compose_network(monkeypatch):
    monkeypatch.setenv("MARKETMIND_DOCKER_NETWORK", "1")
    personal_trades._local("http://server:8000")
    personal_trades._local("http://live-signals:8005")
    personal_trades._local("http://decisions:8001")
    with pytest.raises(ValueError):
        personal_trades._local("http://decisions:8002")
    with pytest.raises(ValueError):
        personal_trades._local("http://external@decisions:8001")
    with pytest.raises(ValueError):
        personal_trades._local("http://other-service:8005")
    with pytest.raises(ValueError):
        personal_trades._local("http://live-signals:9000")
    with pytest.raises(ValueError):
        personal_trades._local("http://server:8001")
    with pytest.raises(ValueError):
        personal_trades._local("http://server:8000?external=true")
    monkeypatch.setenv("MARKETMIND_DOCKER_NETWORK", "0")
    with pytest.raises(ValueError):
        personal_trades._local("http://live-signals:8005")
    with pytest.raises(ValueError):
        personal_trades._local("http://server:8000")


def connected_feed(tokens=(1,)) -> TickFeed:
    feed = TickFeed("http://127.0.0.1:8005")
    feed.set_tokens(tokens)
    feed.apply({"ws": {"state": "connected", "connected": True}, "ticks": {}})
    return feed


def tick_payload(token: int, ltp: float, at: datetime) -> dict:
    return {"ws": {"state": "connected", "connected": True},
            "ticks": {str(token): {"ltp": ltp, "exchange_ts": at.astimezone(UTC).isoformat(),
                                   "recv_ts": at.astimezone(UTC).isoformat(), "recv_epoch": at.timestamp()}}}


def test_a_tick_through_the_stop_raises_stop_hit_on_the_tick_without_a_rest_read(setup):
    tracker, upstream, _ = setup
    run(sync(upstream, tracker, NOW))                                  # position open, levels (stop 42) known
    tracker.feed = connected_feed()
    reads = upstream.count("/broker/kite/positions")
    at = NOW + timedelta(seconds=30)
    fresh = tracker.feed.apply(tick_payload(1, 41.5, at))              # through the stop on the stream
    checked = run(tracker.on_ticks(fresh, now=at + timedelta(milliseconds=300)))
    assert checked == 1 and types(tracker) == ["PERSONAL_OPENED", "STOP_HIT"]
    hit = [e for e in upstream.inbox if e["event_type"] == "STOP_HIT"][0]          # delivered at once
    assert hit["price"] == 41.5 and hit["price_source"] == WS_SOURCE and hit["quote_basis"] == "KITE_TICK_TIME"
    assert hit["latency_seconds"] == 0.3                                # Kite tick time -> emitted, not the server's
    assert upstream.count("/broker/kite/positions") == reads           # no extra REST call on the tick path
    view = tracker.positions(NOW)["items"][0]
    assert view["ltp"] == 41.5 and view["price_source"] == WS_SOURCE


def test_ticks_outside_the_session_or_too_old_raise_nothing(setup):
    tracker, upstream, _ = setup
    run(sync(upstream, tracker, NOW))
    tracker.feed = connected_feed()
    old = NOW - timedelta(minutes=5)
    fresh = tracker.feed.apply(tick_payload(1, 41.0, old))
    assert run(tracker.on_ticks(fresh, now=NOW)) == 0                    # 5 minutes old: no alert (T-253 rule)
    night = datetime(2026, 10, 5, 22, 0, tzinfo=personal_trades.IST)
    fresh = tracker.feed.apply(tick_payload(1, 41.0, night))
    assert run(tracker.on_ticks(fresh, now=night)) == 0                  # market closed
    assert types(tracker) == ["PERSONAL_OPENED"]


def test_target_on_the_tick_is_once_and_the_rest_pass_uses_the_live_price(setup):
    tracker, upstream, _ = setup
    run(sync(upstream, tracker, NOW))
    tracker.feed = connected_feed()
    at = NOW + timedelta(seconds=10)
    run(tracker.on_ticks(tracker.feed.apply(tick_payload(1, 60.5, at)), now=at))
    upstream.ltp = 52.0                                                # the REST snapshot still shows the old price
    run(sync(upstream, tracker, at + timedelta(seconds=2)))
    run(tracker.on_ticks(tracker.feed.apply(tick_payload(1, 60.6, at + timedelta(seconds=3))), now=at + timedelta(seconds=3)))
    assert types(tracker).count("TARGET_1_HIT") == 1
    view = tracker.positions(NOW)["items"][0]
    assert view["ltp"] == 60.6 and view["price_source"] == WS_SOURCE   # REST 52.0 never overwrote the live tick


def test_prices_endpoint_live_then_delayed_when_the_stream_drops(setup):
    tracker, upstream, _ = setup
    run(sync(upstream, tracker, NOW))
    tracker.feed = connected_feed()
    at = NOW + timedelta(seconds=5)
    tracker.feed.apply(tick_payload(1, 53.0, at))
    body = tracker.live_prices(at + timedelta(seconds=2))
    item = body["items"][0]
    assert item["ltp"] == 53.0 and item["source"] == WS_SOURCE and item["delayed"] is False and item["age_seconds"] == 2.0
    assert body["quote"]["source"] == "KITE_WS" and body["quote"]["state"] == "LIVE"
    assert body["quote"]["label"] == "live · Kite stream" and isinstance(body["alert_seq"], int)

    tracker.feed._mark("down", error="ConnectError")                   # websocket / stream lost
    body = tracker.live_prices(at + timedelta(seconds=3))
    item = body["items"][0]
    assert item["source"] == REST_SOURCE and item["delayed"] is True and item["ltp"] == 52.0
    assert body["quote"]["source"] == "KITE_REST" and body["quote"]["delayed"] is True
    assert body["quote"]["label"].startswith("delayed · Kite positions snapshot (live stream down)")


def test_without_a_feed_the_quote_is_labelled_delayed_never_live_stream(setup):
    tracker, upstream, _ = setup
    run(sync(upstream, tracker, NOW))
    q = tracker.positions(NOW + timedelta(seconds=1))["quote"]
    assert q["state"] == "LIVE" and q["source"] == "KITE_REST" and q["delayed"] is True
    assert "live stream not running" in q["label"]


def test_held_contracts_are_the_leased_tokens_and_a_new_set_reconnects(setup):
    tracker, upstream, _ = setup
    run(sync(upstream, tracker, NOW))
    assert tracker.open_tokens() == {1}
    feed = TickFeed("http://127.0.0.1:8005")
    assert feed.set_tokens(tracker.open_tokens()) is True and feed.set_tokens({1}) is False
    assert feed.set_tokens({1, 7}) is True and feed.tokens == frozenset({1, 7})


def test_stream_reader_subscribes_the_held_tokens_and_parses_ticks():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        at = datetime.now(UTC).isoformat()
        line = json.dumps({"ws": {"state": "connected", "connected": True},
                           "ticks": {"1": {"ltp": 41.0, "exchange_ts": at, "recv_ts": at, "recv_epoch": 0},
                                     "99": {"ltp": 5.0, "exchange_ts": at, "recv_ts": at, "recv_epoch": 0}}})
        return httpx.Response(200, content=f": hello\n\ndata: {line}\n\n".encode(),
                              headers={"content-type": "text/event-stream"})

    feed = TickFeed("http://127.0.0.1:8005", transport=httpx.MockTransport(handler), retry_s=0.05)
    feed.set_tokens({1, 11415554})
    got = []

    async def drive():
        async def on_ticks(fresh):
            got.append(fresh)
            feed.stop()
        task = asyncio.create_task(feed.run(on_ticks))
        await asyncio.wait_for(task, 3)

    asyncio.run(drive())
    assert "tokens=1%2C11415554" in seen["url"] or "tokens=1,11415554" in seen["url"]
    assert list(got[0]) == [1] and got[0][1].ltp == 41.0 and got[0][1].at_basis == "KITE_EXCHANGE_TIME"   # 99: not ours


def test_tick_to_inbox_within_one_second_through_the_worker(setup, monkeypatch):
    """End to end on the wall clock: SSE tick crossing the stop -> TickFeed -> coalescing evaluator -> STOP_HIT POSTed
    to the inbox in under 1 s (fake engine stream, mocked Orchestrator)."""
    tracker, upstream, _ = setup
    run(sync(upstream, tracker, NOW))
    monkeypatch.setattr(personal_trades, "market_open", lambda now, cfg: (True, "OPEN"))
    monkeypatch.setattr(type(tracker), "_quote_ok", lambda self, at, now: at is not None)
    tracker.cfg.quote_max_age_seconds = 30
    sent = {}

    def engine(request: httpx.Request) -> httpx.Response:
        at = datetime.now(UTC)
        sent["at"] = time.monotonic()
        line = json.dumps(tick_payload(1, 41.0, at))
        return httpx.Response(200, content=f"data: {line}\n\n".encode(), headers={"content-type": "text/event-stream"})

    tracker.feed = TickFeed(tracker.cfg.signal_engine_base, transport=httpx.MockTransport(engine), retry_s=5)
    inbox_at = {}
    real = upstream.handler

    def orchestrator(request):
        response = real(request)
        if request.url.path.endswith("/inbox/personal-events") and json.loads(request.content)["event_type"] == "STOP_HIT":
            inbox_at.setdefault("at", time.monotonic())
        return response

    tracker.transport = httpx.MockTransport(orchestrator)

    async def drive():
        worker = asyncio.create_task(tracker.tick_worker())
        end = time.monotonic() + 3
        while "at" not in inbox_at and time.monotonic() < end:
            await asyncio.sleep(0.01)
        worker.cancel()
        try:
            await worker
        except asyncio.CancelledError:
            pass

    asyncio.run(drive())
    assert "at" in inbox_at, "STOP_HIT never reached the inbox"
    assert inbox_at["at"] - sent["at"] < 1.0
    assert upstream.count("/broker/kite/positions") == 1                # only the initial REST read


def test_live_tick_respects_the_quote_age_limit():
    class T(live_ticks.LivePriceMixin):
        cfg = personal_trades.PersonalConfig()
    t = T()
    t.feed = connected_feed((5,))
    now = datetime(2026, 10, 8, 10, 0, tzinfo=UTC)
    t.feed.latest[5] = LiveTick(5, 10.0, now - timedelta(seconds=31), now, "KITE_EXCHANGE_TIME")
    assert t.live_tick(5, now) is None
    t.feed.latest[5] = LiveTick(5, 10.0, now - timedelta(seconds=2), now, "KITE_EXCHANGE_TIME")
    assert t.live_tick(5, now).ltp == 10.0


def test_t1327_one_price_the_last_stream_tick_survives_the_rest_pass_with_its_own_age(setup):
    """T-1327 (live 22 Oct RELIANCE NOV 1190 PE: Desk 'LTP 33.90 STALE delayed (Kite snapshot)' while the stream's last
    trade was 33.45). A contract that has not ticked within the quote age keeps the stream's last trade as its price;
    the REST positions snapshot never replaces it while the stream is connected, and every read serves that one price."""
    tracker, upstream, _ = setup
    run(sync(upstream, tracker, NOW))
    tracker.feed = connected_feed()
    at = NOW + timedelta(seconds=5)
    run(tracker.on_ticks(tracker.feed.apply(tick_payload(1, 53.0, at)), now=at))
    upstream.ltp = 52.5                                                 # Kite's REST snapshot disagrees
    later = at + timedelta(seconds=40)                                  # no trade for 40 s (quote age 30 s)
    # stream heartbeat; the engine confirms the token is still subscribed (review 23 Oct: required when REST disagrees)
    tracker.feed.apply({"ws": {"state": "connected", "connected": True}, "ticks": {}, "subscribed": [1]})
    run(sync(upstream, tracker, later))
    feed = tracker.live_prices(later)["items"][0]
    view = tracker.positions(later)["items"][0]
    assert feed["ltp"] == view["ltp"] == view["price"]["ltp"] == 53.0
    assert feed["source"] == view["price"]["source"] == view["price_source"] == "KITE_WS_TICK_LAST"
    assert feed["age_seconds"] == view["price"]["age_seconds"] == 40.0
    assert feed["price_at"] == view["price"]["price_at"] == at.astimezone(UTC).isoformat()
    assert view["price"]["label"] == "last trade 10:00:05 · Kite stream (no trade since)"
    assert view["pnl"] == feed["pnl"]


def test_t1327_rest_snapshot_is_the_price_only_when_the_stream_has_no_tick(setup):
    tracker, upstream, _ = setup
    run(sync(upstream, tracker, NOW))
    tracker.feed = connected_feed()
    at = NOW + timedelta(seconds=5)
    run(tracker.on_ticks(tracker.feed.apply(tick_payload(1, 53.0, at)), now=at))
    tracker.feed._mark("down", error="ConnectError")
    upstream.ltp = 52.5
    run(sync(upstream, tracker, at + timedelta(seconds=40)))
    view = tracker.positions(at + timedelta(seconds=41))["items"][0]
    assert view["ltp"] == view["price"]["ltp"] == 52.5 and view["price"]["source"] == REST_SOURCE
    assert view["price"]["delayed"] is True and view["price"]["label"].startswith("delayed · Kite positions snapshot")


def test_review_silent_subscription_old_tick_loses_to_rest_and_the_stop_fires(setup):
    """Review 23 Oct: the stream's last tick of the day used to win over REST however old while the socket was up. A
    token whose subscription went silent (collector `pinned_subscription_missing`) froze the tracker's price, so the
    REST pass never raised STOP_HIT. An old tick that REST disagrees with, and that the engine does not confirm as
    still subscribed, is not the price: the REST snapshot is, and the stop fires on it."""
    tracker, upstream, _ = setup
    run(sync(upstream, tracker, NOW))                                    # stop 42
    tracker.feed = connected_feed()
    at = NOW + timedelta(seconds=5)
    run(tracker.on_ticks(tracker.feed.apply(tick_payload(1, 53.0, at)), now=at))
    tracker.feed.apply({"ws": {"state": "connected", "connected": True}, "ticks": {}, "subscribed": []})   # silent
    upstream.ltp = 41.0                                                  # the market went through the stop
    later = at + timedelta(seconds=40)
    run(sync(upstream, tracker, later))
    view = tracker.positions(later)["items"][0]
    assert view["ltp"] == view["price"]["ltp"] == 41.0 and view["price"]["source"] == REST_SOURCE
    assert "STOP_HIT" in types(tracker)


def test_review_old_tick_kept_only_while_rest_agrees_when_subscription_is_unreported(setup):
    tracker, upstream, _ = setup
    run(sync(upstream, tracker, NOW))
    tracker.feed = connected_feed()                                      # engine reports no subscription list
    at = NOW + timedelta(seconds=5)
    run(tracker.on_ticks(tracker.feed.apply(tick_payload(1, 53.0, at)), now=at))
    upstream.ltp = 53.0                                                  # truly no trade since
    later = at + timedelta(seconds=40)
    run(sync(upstream, tracker, later))
    view = tracker.positions(later)["items"][0]
    assert view["price"]["source"] == "KITE_WS_TICK_LAST" and view["price"]["age_seconds"] == 40.0
    upstream.ltp = 52.5                                                  # REST moved, subscription unknown: REST wins
    run(sync(upstream, tracker, later + timedelta(seconds=3)))
    view = tracker.positions(later + timedelta(seconds=3))["items"][0]
    assert view["ltp"] == 52.5 and view["price"]["source"] == REST_SOURCE

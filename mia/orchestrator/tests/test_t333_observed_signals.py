"""T-333 (R-098): the Observed-signals live board backend. Signals are read from the gateway's engine_signals table; tracking
comes from injected LTP samples (no engine, no Kite, no network). Observe-only: there must be no way to approve one."""
import asyncio
import json
import sys
from datetime import datetime, timedelta
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI

from orchestrator import observed_signals as ob
from orchestrator.ideas.store import IdeaStore
from orchestrator.observed_signals import Bar, IST, ObservedSignals, evaluate, track
from orchestrator.observed_signals_router import build_router
from orchestrator.signal_router import _SCHEMA

DAY = "2026-10-06"
OPEN_AT = datetime(2026, 10, 6, 10, 25, tzinfo=IST)           # 5m bar 10:20 closed 10:25
EXIT_AT = datetime(2026, 10, 6, 14, 30, tzinfo=IST)


@pytest.fixture(autouse=True)
def no_memo(monkeypatch):
    monkeypatch.setattr(ob, "MEMO_SECONDS", 0)
    monkeypatch.setattr(ob, "SERVE_STALE_SECONDS", 0)   # T-2301: every read builds (no kept view served)


@pytest.fixture
def live(tmp_path):
    store = IdeaStore(tmp_path / "o.sqlite3", "LIVE")
    store.initialize()
    with store.connect() as conn:
        conn.executescript(_SCHEMA)
    return store


def add(live, sid, side="CE", entry=100.0, stop=99.0, bar_open="2026-10-06T10:20:00+05:30", status="observed",
        symbol="NIFTY", session=DAY, conditions=None):
    payload = {"trigger_close": entry, "invalidation": stop, "underlying_label": "NIFTY 50", "token": 256265,
               "trigger_bar": {"tf": "5m", "ts_open": bar_open}, "config_hash": "c41d",
               "conditions": conditions or [{"id": "a", "ok": True, "label": "5m close above 15m EMA200"},
                                            {"id": "b", "ok": False, "label": "1H RSI above 50"}]}
    with live.connect() as conn:
        conn.execute("INSERT INTO engine_signals (signal_id, session, symbol, side, bar_open, received_at, status, reason,"
                     " idea_id, would_be_json, payload_json) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                     (sid, session, symbol, side, bar_open, "2026-10-06T10:25:03+05:30", status, "x", None, None,
                      json.dumps(payload)))


class Feed:
    """A controllable clock and engine LTP."""

    def __init__(self, at, ltp=100.0, reason=None):
        self.now, self.ltp, self.reason, self.calls = at, ltp, reason, []

    async def fetch(self, symbol):
        self.calls.append(symbol)
        if self.reason:
            return None, self.reason
        return self.ltp, None


def service(live, feed, window_end=None):
    return ObservedSignals(live, clock=lambda: feed.now, ltp_fetch=feed.fetch, window_end=window_end or (lambda: EXIT_AT.timetz().replace(tzinfo=None)))


def step(svc, feed, at, ltp):
    feed.now, feed.ltp = at, ltp
    return asyncio.run(svc.view())


def one(view, sid):
    return next(s for s in view["signals"] if s["id"] == sid)


def test_ce_status_transitions_and_levels(live):
    add(live, "ce000001")
    feed = Feed(OPEN_AT - timedelta(minutes=1))
    svc = service(live, feed)
    v = asyncio.run(svc.view())
    s = one(v, "ce000001")
    assert s["status"] == "WATCHING" and s["tracking"] is None and s["tracking_reason"] == "SIGNAL_BAR_NOT_CLOSED"
    assert (s["entry"], s["stop"], s["target_1r"], s["target_1_5r"]) == (100.0, 99.0, 101.0, 101.5)
    assert s["approvable"] is False and s["label_text"] == "UNPROVEN · watch only · not trackable"
    assert s["time_exit_at"].startswith("2026-10-06T14:30") and s["signal_at"].startswith("2026-10-06T10:25")
    assert s["why"] == "5m close above 15m EMA200" and s["family"] == "INTRADAY_44EMA_PULLBACK" and s["side"] == "CE"
    s = one(step(svc, feed, OPEN_AT + timedelta(minutes=1), 100.3), "ce000001")
    assert s["status"] == "RUNNING" and s["tracking"]["r_so_far"] == 0.3 and s["tracking"]["price_now"] == 100.3
    s = one(step(svc, feed, OPEN_AT + timedelta(minutes=2), 101.1), "ce000001")
    assert s["status"] == "R1_HIT" and s["closed"] is False and s["tracking"]["mfe_r"] == 1.1
    s = one(step(svc, feed, OPEN_AT + timedelta(minutes=3), 101.6), "ce000001")
    assert s["status"] == "R15_HIT" and s["closed"] is True and s["tracking"]["r15_minutes"] == 3.0
    s = one(step(svc, feed, OPEN_AT + timedelta(minutes=4), 98.9), "ce000001")      # stop after both targets
    t = s["tracking"]
    assert s["status"] == "R15_HIT" and t["stopped"] is True and t["r_so_far"] == -1.0 and t["mae_r"] == 1.1
    assert t["r_at_1r"] == 1.0 and t["r_at_1_5r"] == 1.5 and t["source"] == "LTP_SAMPLES" and t["samples"] == 5 - 1
    n = len(feed.calls)
    asyncio.run(svc.view())
    assert len(feed.calls) == n, "a stopped signal is not sampled again"


def test_pe_is_direction_aware_and_stop(live):
    add(live, "pe000001", side="PE", entry=100.0, stop=101.0)
    add(live, "pe000002", side="PE", entry=100.0, stop=101.0, bar_open="2026-10-06T10:25:00+05:30")
    feed = Feed(OPEN_AT + timedelta(minutes=1))
    svc = service(live, feed)
    s = one(step(svc, feed, OPEN_AT + timedelta(minutes=1), 100.2), "pe000001")
    assert s["status"] == "RUNNING" and s["tracking"]["r_so_far"] == -0.2
    assert (s["target_1r"], s["target_1_5r"]) == (99.0, 98.5)
    s = one(step(svc, feed, OPEN_AT + timedelta(minutes=2), 99.0), "pe000001")
    assert s["status"] == "R1_HIT" and s["tracking"]["r_so_far"] == 1.0
    s = one(step(svc, feed, OPEN_AT + timedelta(minutes=3), 101.2), "pe000001")
    assert s["status"] == "R1_HIT" and s["tracking"]["stopped"] is True and s["closed"] is True
    other = one(asyncio.run(svc.view()), "pe000002")           # second signal (bar 10:25 closes 10:30) is not tracked at 10:28
    assert other["status"] == "WATCHING" and other["tracking_reason"] == "SIGNAL_BAR_NOT_CLOSED"
    s = one(step(svc, feed, OPEN_AT + timedelta(minutes=6), 101.5), "pe000002")
    assert s["status"] == "STOP" and s["tracking"]["r_so_far"] == -1.0 and s["closed"] is True


def test_time_exit_after_window_and_expired_without_samples(live):
    add(live, "te000001")
    add(live, "te000002", symbol="BANKNIFTY", bar_open="2026-10-06T14:25:00+05:30")   # closes 14:30: never sampled
    feed = Feed(EXIT_AT - timedelta(minutes=2))
    svc = service(live, feed)
    s = one(step(svc, feed, EXIT_AT - timedelta(minutes=1), 100.4), "te000001")
    assert s["status"] == "RUNNING"
    v = step(svc, feed, EXIT_AT + timedelta(minutes=1), 123.0)        # after the exit: no fetch, no new sample
    s = one(v, "te000001")
    assert s["status"] == "TIME_EXIT" and s["closed"] is True and s["tracking"]["price_now"] == 100.4
    assert s["tracking"]["r_at_1r"] == 0.4 and v["session_live"] is False
    never = one(v, "te000002")
    assert never["status"] == "EXPIRED" and never["tracking"] is None and never["tracking_reason"] == "SESSION_OVER_NO_SAMPLES"
    assert asyncio.run(svc.view())["counts"] == {"total": 2, "running": 0, "closed": 2}


def test_past_session_without_cache_is_expired_not_faked(live):
    add(live, "ps000001", session="2026-10-05", bar_open="2026-10-05T10:20:00+05:30")
    feed = Feed(OPEN_AT + timedelta(minutes=1))
    svc = service(live, feed)
    v = asyncio.run(svc.view("2026-10-05"))
    s = one(v, "ps000001")
    assert s["status"] == "EXPIRED" and s["tracking"] is None and feed.calls == []


def test_tie_rule_stop_first_and_mfe_not_counted():
    t0 = OPEN_AT
    bars = [Bar(t0, 100, 100.2, 99.9, 100.1), Bar(t0 + timedelta(minutes=1), 100.1, 102.0, 98.9, 101.0)]
    blk = track("CE", 100.0, 99.0, t0, EXIT_AT, bars, (101.0, t0 + timedelta(minutes=1)), t0, 2, t0 + timedelta(minutes=2))
    assert blk["status"] == "STOP" and blk["stopped"] and blk["r_at_1r"] == -1.0 and blk["mfe_r"] == 0.2
    assert blk["r1_minutes"] is None and blk["r_so_far"] == -1.0


def test_engine_unreachable_is_null_tracking_with_reason(live):
    add(live, "un000001")
    feed = Feed(OPEN_AT + timedelta(minutes=2), reason="ENGINE_UNREACHABLE")
    svc = service(live, feed)
    v = asyncio.run(svc.view())
    s = one(v, "un000001")
    assert s["tracking"] is None and s["status"] == "UNTRACKED" and s["tracking_reason"] == "ENGINE_UNREACHABLE"
    assert v["engine"] == "UNREACHABLE" and s["closed"] is False

    async def boom(symbol):
        raise RuntimeError("down")
    svc2 = ObservedSignals(live, clock=lambda: feed.now, ltp_fetch=boom, window_end=lambda: EXIT_AT.timetz().replace(tzinfo=None))
    assert one(asyncio.run(svc2.view()), "un000001")["tracking"] is None


def test_engine_down_after_samples_keeps_last_values_marked_stale(live):
    add(live, "st000001")
    feed = Feed(OPEN_AT + timedelta(minutes=1))
    svc = service(live, feed)
    step(svc, feed, OPEN_AT + timedelta(minutes=1), 100.4)
    feed.reason = "ENGINE_UNREACHABLE"
    s = one(step(svc, feed, OPEN_AT + timedelta(minutes=2), 0), "st000001")
    assert s["tracking"]["stale"] is True and s["tracking"]["price_now"] == 100.4 and s["tracking_reason"] == "ENGINE_UNREACHABLE"


def test_real_engine_client_reports_unreachable_without_faking(live):
    add(live, "rc000001")
    now = OPEN_AT + timedelta(minutes=2)
    svc = ObservedSignals(live, clock=lambda: now, engine_url="http://127.0.0.1:9", timeout=1.0,
                          window_end=lambda: EXIT_AT.timetz().replace(tzinfo=None))
    s = one(asyncio.run(svc.view()), "rc000001")
    assert s["tracking"] is None and s["tracking_reason"] == "ENGINE_UNREACHABLE"


def test_lists_only_observed_newest_first_and_empty_table(live):
    feed = Feed(OPEN_AT + timedelta(minutes=30))
    svc = service(live, feed)
    assert asyncio.run(svc.view())["signals"] == []
    add(live, "o0000001", bar_open="2026-10-06T10:00:00+05:30")
    add(live, "o0000002", bar_open="2026-10-06T10:20:00+05:30")
    add(live, "a0000003", bar_open="2026-10-06T10:10:00+05:30", status="accepted")
    add(live, "b0000004", bar_open="2026-10-06T10:15:00+05:30", status="blocked")
    v = asyncio.run(svc.view())
    assert [s["id"] for s in v["signals"]] == ["o0000002", "o0000001"]
    assert v["approvable"] is False and v["mode"] == "observe" and "not trackable" in v["notice"]


def test_missing_table_is_an_empty_board(tmp_path):
    store = IdeaStore(tmp_path / "n.sqlite3", "LIVE")
    store.initialize()
    feed = Feed(OPEN_AT)
    assert asyncio.run(service(store, feed).view())["signals"] == []


def test_partial_flag_when_tracking_started_late(live):
    add(live, "pa000001")
    feed = Feed(OPEN_AT + timedelta(minutes=30))
    svc = service(live, feed)
    s = one(step(svc, feed, OPEN_AT + timedelta(minutes=30), 100.2), "pa000001")
    assert s["tracking"]["partial"] is True and "earlier extremes are unknown" in s["tracking"]["note"]


# -- T-366 (audit X2a / X2b): sparse samples and frozen prices ---------------------------------------------------------

def test_a_target_touch_after_a_long_sampling_gap_is_uncertain_not_r1_hit(live):   # X2a repro
    add(live, "gap00001")   # CE entry 100, stop 99 (1 point risk), signal closes 10:25
    feed = Feed(OPEN_AT)
    svc = service(live, feed)
    assert one(step(svc, feed, OPEN_AT + timedelta(minutes=1), 100.2), "gap00001")["status"] == "RUNNING"
    # nobody polled for 39 minutes: the true path may have touched 98.5 (the stop) and come back; only 101.2 (+1.2R) is seen
    s = one(step(svc, feed, OPEN_AT + timedelta(minutes=40), 101.2), "gap00001")
    assert s["status"] == "UNCERTAIN" and s["tracking"]["uncertain"] is True
    assert "stop may have been touched first" in s["tracking"]["uncertain_reason"]
    assert s["tracking"]["sampling_gap_minutes"] > ob.GAP_MAX_MINUTES


def test_a_target_touch_with_continuous_samples_is_still_r1_hit(live):   # control for X2a
    add(live, "gap00002")
    feed = Feed(OPEN_AT)
    svc = service(live, feed)
    step(svc, feed, OPEN_AT + timedelta(minutes=1), 100.2)
    step(svc, feed, OPEN_AT + timedelta(minutes=2), 100.6)
    s = one(step(svc, feed, OPEN_AT + timedelta(minutes=3), 101.2), "gap00002")
    assert s["status"] == "R1_HIT" and s["tracking"]["uncertain"] is False


def test_a_frozen_price_is_not_stamped_with_the_current_time(live):   # X2b repro
    add(live, "frz00001")
    feed = Feed(OPEN_AT)
    svc = service(live, feed)
    first = OPEN_AT + timedelta(minutes=1)
    for i in range(9):   # the feed froze at 100.5: every poll returns the same price for 160 minutes
        s = one(step(svc, feed, first + timedelta(minutes=20 * i), 100.5), "frz00001")
    t = s["tracking"]
    assert t["price_at"] == first.isoformat()            # when the value was first seen, not the latest poll
    assert t["stale"] is True and "Not a live price" in t["stale_reason"]
    fresh = one(step(svc, feed, first + timedelta(minutes=161), 100.7), "frz00001")["tracking"]   # the price moved again
    assert fresh["stale"] is False and fresh["price_at"] == (first + timedelta(minutes=161)).isoformat()


def test_the_engines_own_tick_age_is_used_when_it_sends_one(live):
    add(live, "frz00002")
    feed = Feed(OPEN_AT)

    async def fetch(symbol):
        return 100.5, None, 1200.0        # the engine says the last tick is 20 minutes old
    svc = ObservedSignals(live, clock=lambda: feed.now, ltp_fetch=fetch, window_end=lambda: EXIT_AT.timetz().replace(tzinfo=None))
    feed.now = OPEN_AT + timedelta(minutes=30)
    t = one(asyncio.run(svc.view()), "frz00002")["tracking"]
    assert t["price_at"] == (feed.now - timedelta(seconds=1200)).isoformat() and t["stale"] is True


def run_app(app, method, url, **kw):
    async def go():
        transport = httpx.ASGITransport(app=app, client=("127.0.0.1", 50000))
        async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1:8001") as c:
            return await c.request(method, url, **kw)
    return asyncio.run(go())


def test_endpoint_is_read_only_and_no_route_can_approve_an_observed_signal(live):
    add(live, "ep000001")
    feed = Feed(OPEN_AT + timedelta(minutes=1))
    app = FastAPI()
    app.include_router(build_router(live, clock=lambda: feed.now, ltp_fetch=feed.fetch))
    r = run_app(app, "GET", "/api/orchestrator/observed-signals")
    assert r.status_code == 200 and r.json()["signals"][0]["id"] == "ep000001" and r.json()["approvable"] is False
    assert run_app(app, "GET", "/api/orchestrator/observed-signals?date=bad").status_code == 422
    for method in ("POST", "PUT", "PATCH", "DELETE"):
        assert run_app(app, method, "/api/orchestrator/observed-signals", json={}).status_code == 405
        assert run_app(app, method, "/api/orchestrator/observed-signals/ep000001/approve", json={}).status_code == 404
    from fastapi.routing import iter_route_contexts   # T-823: FastAPI >= 0.137 keeps included routers as a tree
    methods = {m for route in iter_route_contexts(app.routes) if "observed" in (route.path or "") for m in (route.methods or ())}
    assert "GET" in methods and methods <= {"GET", "HEAD"}   # non-empty: an empty route walk must not pass
    # the gateway's only POST routes accept NEW engine signals; none takes an id of an existing one for approval
    from orchestrator.signal_router import build_router as build_signal_router
    gw = build_signal_router(None, None, live)
    posts = sorted(route.path for route in gw.routes if "POST" in getattr(route, "methods", ()))
    assert posts == ["/api/orchestrator/signals", "/api/orchestrator/signals/intraday"]
    for module in ("observed_signals.py", "observed_signals_router.py"):
        text = (Path(__file__).resolve().parents[1] / module).read_text(encoding="utf-8")
        for banned in ("place_order", "modify_order", "cancel_order", "save_ideas", "approve(", "/approve", "inbox", "import signal_engine", "from signal_engine"):
            assert banned not in text, (module, banned)


# --- parity with signal_engine.outcomes.evaluate (tests only: the Orchestrator module never imports the engine) --------
def _engine_outcomes():
    mia = str(Path(__file__).resolve().parents[2])
    if mia not in sys.path:
        sys.path.insert(0, mia)
    pytest.importorskip("signal_engine.outcomes")
    from signal_engine import outcomes
    from signal_engine.types import Bar as EngineBar
    return outcomes, EngineBar


def _series(t0, spec):
    return [(t0 + timedelta(minutes=m), o, h, l, c) for m, o, h, l, c in spec]


SCENARIOS = {
    "ce_r1_r15_time": ("CE", 100.0, 99.0, [(0, 100, 100.5, 99.8, 100.4), (3, 100.4, 101.0, 100.3, 100.9), (5, 100.9, 101.6, 100.8, 101.5)]
                       + [(m, 101.2, 101.3, 101.1, 101.2) for m in range(6, 270)]),
    "ce_tie": ("CE", 100.0, 99.0, [(0, 100, 100.2, 99.9, 100.1), (1, 100.1, 102.0, 98.9, 101)]),
    "pe_targets": ("PE", 100.0, 101.0, [(0, 100, 100.3, 99.5, 99.6), (2, 99.6, 99.7, 98.4, 98.6)] + [(m, 98.8, 98.9, 98.7, 98.8) for m in range(3, 13)]),
    "pe_stop": ("PE", 100.0, 101.0, [(0, 100, 101.2, 99.9, 101)]),
    "ce_open": ("CE", 100.0, 99.0, [(m, 100, 100.1, 99.9, 100) for m in range(30)]),
    "ce_time": ("CE", 100.0, 99.0, [(m, 100, 100.1, 99.9, 100) for m in range(269)] + [(269, 100.0, 100.4, 99.9, 100.5)]),
    "no_bars": ("CE", 100.0, 99.0, []),
    "invalid_wrong_side": ("CE", 100.0, 100.5, [(0, 100, 100, 100, 100)]),
    "invalid_zero": ("PE", 100.0, 100.0, [(0, 100, 100, 100, 100)]),
    "bar_before_signal": ("CE", 100.0, 99.0, [(-5, 100, 100, 100, 100)]),
}


@pytest.mark.parametrize("name", sorted(SCENARIOS))
def test_parity_with_engine_outcomes_rules(name):
    outcomes, EngineBar = _engine_outcomes()
    side, entry, stop, spec = SCENARIOS[name]
    ours = [Bar(*row) for row in _series(OPEN_AT.replace(hour=10, minute=0), spec)]
    theirs = [EngineBar("NIFTY 50", "1m", ts, o, h, l, c, 10, "TICKS", 3) for ts, o, h, l, c in _series(OPEN_AT.replace(hour=10, minute=0), spec)]
    t0 = OPEN_AT.replace(hour=10, minute=0)
    assert evaluate(side, entry, stop, t0, ours, EXIT_AT) == outcomes.evaluate(side, entry, stop, t0, theirs, EXIT_AT)
    assert outcomes.TARGETS_R == ob.TARGETS_R


def test_t1908_one_ist_and_the_same_output():
    """T-1908: observed_signals uses orchestrator.clock.IST (it had its own fixed-offset copy); the stamps it writes
    are unchanged: +05:30, the same wall time."""
    from datetime import timezone
    from orchestrator import clock
    assert ob.IST is clock.IST
    assert ob.to_ist(datetime(2026, 10, 6, 4, 0, tzinfo=timezone.utc)).isoformat() == "2026-10-06T09:30:00+05:30"

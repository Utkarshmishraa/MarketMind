"""T-333 (R-098) / T-560: observed signal-engine signals and their bar outcomes. The walk (evaluate) is tested in
test_t2989_one_outcome_engine.py (T-2989: the collector copy it was compared with is deleted); the shared fixtures (the engine_signals store, a signal, a clock) serve
the outcome tests (test_t560). T-3266: the live board (sampled tracking, its view and its route) is deleted with the old
Desk, and its tests with it. SIMULATED rows; no engine, no Kite, no network; nothing can be approved."""
import asyncio
import json
from datetime import datetime

import httpx
import pytest

from ideas import observed_signals as ob
from ideas.ideas.store import IdeaStore
from ideas.observed_signals import IST, ObservedSignals
from ideas.signal_router import _SCHEMA

DAY = "2026-10-06"
OPEN_AT = datetime(2026, 10, 6, 10, 25, tzinfo=IST)           # 5m bar 10:20 closed 10:25
EXIT_AT = datetime(2026, 10, 6, 14, 30, tzinfo=IST)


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
    """A controllable clock (and the price an old caller passes; nothing samples prices any more)."""

    def __init__(self, at, ltp=100.0, reason=None):
        self.now, self.ltp, self.reason, self.calls = at, ltp, reason, []

    async def fetch(self, symbol):
        self.calls.append(symbol)
        if self.reason:
            return None, self.reason
        return self.ltp, None


def service(live, feed, window_end=None):
    return ObservedSignals(live, clock=lambda: feed.now, window_end=window_end or (lambda: EXIT_AT.timetz().replace(tzinfo=None)))


def run_app(app, method, url, **kw):
    async def go():
        transport = httpx.ASGITransport(app=app, client=("127.0.0.1", 50000))
        async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1:8001") as c:
            return await c.request(method, url, **kw)
    return asyncio.run(go())


def test_t1908_one_ist_and_the_same_output():
    """T-1908: observed_signals uses ideas.clock.IST (it had its own fixed-offset copy); the stamps it writes
    are unchanged: +05:30, the same wall time."""
    from datetime import timezone
    from ideas import clock
    assert ob.IST is clock.IST
    assert ob.to_ist(datetime(2026, 10, 6, 4, 0, tzinfo=timezone.utc)).isoformat() == "2026-10-06T09:30:00+05:30"

"""T-333 (R-098) / T-560: observed signal-engine signals and their bar outcomes. The walk (evaluate) is a copy of the
engine's T-300 rules, checked field by field here; the shared fixtures (the engine_signals store, a signal, a clock) serve
the outcome tests (test_t560). T-3266: the live board (sampled tracking, its view and its route) is deleted with the old
Desk, and its tests with it. SIMULATED rows; no engine, no Kite, no network; nothing can be approved."""
import asyncio
import json
import sys
from datetime import datetime, timedelta
from pathlib import Path

import httpx
import pytest

from ideas import observed_signals as ob
from ideas.ideas.store import IdeaStore
from ideas.observed_signals import Bar, IST, ObservedSignals, evaluate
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


def _engine_outcomes():
    mia = str(Path(__file__).resolve().parents[2])
    if mia not in sys.path:
        sys.path.insert(0, mia)
    import collector.outcomes  # noqa: F401
    from collector import outcomes
    from collector.types import Bar as EngineBar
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
    """T-1908: observed_signals uses ideas.clock.IST (it had its own fixed-offset copy); the stamps it writes
    are unchanged: +05:30, the same wall time."""
    from datetime import timezone
    from ideas import clock
    assert ob.IST is clock.IST
    assert ob.to_ist(datetime(2026, 10, 6, 4, 0, tzinfo=timezone.utc)).isoformat() == "2026-10-06T09:30:00+05:30"

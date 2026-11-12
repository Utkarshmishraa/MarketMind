"""T-3257 (in-app timing 8 Nov 2026 13:59 IST, the Muhurat session: /session/today 554 ms against 500 ms for 17 min).

Root cause: inside the watched hours the Session checks' inputs (ideas health, AI status, Kite profile check) are served
stale for STALE_SECONDS (120 s) only. On a quiet session the header's reads came back after longer than that, so each
read measured all three again while it waited. Now a keeper (src.core.swr.Keeper, the one the news pages use) re-measures
them inside the watched hours, while a page read them in the last KEEP_READ_WITHIN_SECONDS, once they are KEEP_SECONDS
old; a read after a long quiet spell is served at once. Off the watched hours, or once nobody reads, nothing is
re-measured. Fixed IST clock, SIMULATED inputs, no network; counted input reads, no timing assertion. Old code: there was
no keeper, and the read five minutes later measured the three inputs itself."""
from __future__ import annotations

import sys
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

AI_APP_ROOT = Path(__file__).resolve().parents[1]
if str(AI_APP_ROOT) not in sys.path:
    sys.path.insert(0, str(AI_APP_ROOT))

from src.controllers import news_controller, session_controller as sc  # noqa: E402
from src.services import ai_gateway, market_state_service as ms  # noqa: E402

IST = timezone(timedelta(hours=5, minutes=30))
FRI_SESSION = datetime(2026, 10, 30, 11, 0, tzinfo=IST)   # inside the watched hours of a trading day
SAT = datetime(2026, 10, 31, 12, 0, tzinfo=IST)           # weekend


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def _patch(monkeypatch, tmp_path, now_ist):
    calls: list[str] = []
    waited: list[str] = []   # the input loads run on the reader's own thread (the reader waited for them)

    def counted(name, value):
        return lambda *_a: calls.append(name) or value

    load = sc._inputs._load

    def watched_load(key):
        if threading.current_thread() is threading.main_thread():
            waited.append("load")
        return load(key)
    monkeypatch.setattr(sc._inputs, "_load", watched_load)

    clock = Clock()
    monkeypatch.setattr(ms, "ist_now", lambda now=None: now_ist)
    monkeypatch.setattr(sc._inputs, "_clock", clock)
    monkeypatch.setattr(sc.KEEPER, "read_at", {})
    sc._inputs.clear()
    monkeypatch.setattr(sc, "_base_dir", lambda: tmp_path / "session")
    monkeypatch.setattr(sc, "_orchestrator", lambda path: counted("health", {"platform": "healthy"})())
    monkeypatch.setattr(news_controller.kite_auth_service, "get_status", counted("kite", {"tokenValid": True}))
    monkeypatch.setattr(ai_gateway, "status", counted("aiad", {"available": True}))
    return calls, waited, clock


def _keeper_for(clock: Clock, seconds: float) -> int:
    made = 0
    for _ in range(int(seconds // sc.KEEPER_TICK_SECONDS)):
        clock.t += sc.KEEPER_TICK_SECONDS
        made += sc.KEEPER.keep()
    return made


def test_in_session_a_read_after_a_quiet_spell_measures_nothing_itself(monkeypatch, tmp_path):
    calls, waited, clock = _patch(monkeypatch, tmp_path, FRI_SESSION)
    sc.session_today()
    assert waited == ["load"] and sorted(calls) == ["aiad", "health", "kite"]   # the first read measures once
    made = _keeper_for(clock, 300)                              # five quiet minutes (over STALE_SECONDS)
    assert made == int(300 // sc.KEEP_SECONDS)                  # one re-measure per KEEP_SECONDS, never one per tick
    assert sc.KEEP_SECONDS < sc.STALE_SECONDS                   # a kept answer is inside the in-session stale window
    waited.clear()
    body = sc.session_today()
    assert waited == [], "the read measured the inputs itself (old code: it waited for all three)"
    assert body["checks"][0]["status"] == "PASS"


def test_a_load_left_in_flight_by_one_test_is_finished_before_the_next(monkeypatch):
    """T-3321: this leaves one background load running past its own end (as an app start's warm_inputs did); the next
    test failed on the old suite (its first read was served this load's answer, stamped with its own pinned clock)."""
    entered, release = threading.Event(), threading.Event()
    load = sc._inputs._load

    def held(key=None):
        if not threading.current_thread().name.endswith("-warm"):
            return load(key)
        entered.set()
        release.wait(1.0)   # still loading when this test ends
        return {"kite": {"tokenValid": True}, "health": {"platform": "healthy"}, "aiad": {"available": True}}
    monkeypatch.setattr(sc._inputs, "_load", held)
    assert sc._inputs.warm()
    assert entered.wait(5)


def test_off_hours_and_unread_inputs_are_left_alone(monkeypatch, tmp_path):
    calls, _waited, clock = _patch(monkeypatch, tmp_path, SAT)
    sc.session_today()
    assert sorted(calls) == ["aiad", "health", "kite"]          # nothing held: the first read measures once
    assert _keeper_for(clock, 3600) == 0 and len(calls) == 3    # off the watched hours: nothing re-measured

    calls, _waited, clock = _patch(monkeypatch, tmp_path, FRI_SESSION)
    sc.session_today()
    _keeper_for(clock, sc.KEEP_READ_WITHIN_SECONDS)             # kept while it is still being read ...
    asked = len(calls)
    assert asked > 3
    assert _keeper_for(clock, 3600) == 0 and len(calls) == asked   # ... and left alone once nobody reads it

"""T-2298 / T-2420 (perf probe 29-30 Oct 2026): /session/today 0.45-1.19 s on the first read of every half-hourly probe
(06:44, 16:08, 18:09 IST; every later read 20-120 ms), in-app 0.62 s at 17:20 IST.

Root cause: the Session checks' inputs (Kite profile check, Orchestrator health, AIAD status) were served from the
stale-while-revalidate cache only up to STALE_SECONDS (120 s) old. Outside the session nobody reads that often, so
every read after a quiet spell measured all three again while the reader waited. Now market_schedule decides: outside
the watched hours (RECORDER_START..RECORDER_STOP of a trading day) the last measured answer is served at once,
labelled with when it was measured, while one background read replaces it; inside them (and on an unverified day) the
120 s rule stays. Fixed IST clock, SIMULATED inputs, no network. Old code: the off-hours read measured the inputs again
while it waited (3 more input reads before the answer)."""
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
THU_LATE = datetime(2026, 10, 29, 23, 28, tzinfo=IST)     # trading day, after the F&O close
FRI_EARLY = datetime(2026, 10, 30, 6, 44, tzinfo=IST)     # trading day, before the recorder starts (probe 06:44)
FRI_SESSION = datetime(2026, 10, 30, 11, 0, tzinfo=IST)   # inside the session
SAT = datetime(2026, 10, 31, 12, 0, tzinfo=IST)           # weekend


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


GATE_WAIT = 2.0   # an input read waits for the gate at most this long (old code: the read itself waited here)


def _patch(monkeypatch, tmp_path, now_ist):
    """Counted SIMULATED inputs. While ``gate`` is cleared an input read waits for it (up to GATE_WAIT) before it
    counts, so a read that measured the inputs itself shows up as counted reads the moment it returns."""
    calls: list[str] = []
    gate = threading.Event()
    gate.set()

    def counted(name, value):
        def run(*_a):
            gate.wait(GATE_WAIT)
            calls.append(name)
            return value
        return run

    clock = Clock()
    monkeypatch.setattr(ms, "ist_now", lambda now=None: now_ist)
    monkeypatch.setattr(sc._inputs, "_clock", clock)   # the module's own cache and window, on a pinned clock
    sc._inputs.clear()
    monkeypatch.setattr(sc, "_base_dir", lambda: tmp_path / "session")
    monkeypatch.setattr(sc, "_orchestrator", lambda path: counted(path, {"platform": "healthy"})())
    monkeypatch.setattr(news_controller.kite_auth_service, "get_status", counted("kite", {"tokenValid": True}))
    monkeypatch.setattr(ai_gateway, "status", counted("aiad", {"available": True}))
    return calls, clock, gate


def _join_refresh():
    for thread in threading.enumerate():
        if thread.name == "swr-session-today":
            thread.join(5)


def test_watched_hours_follow_the_market_schedule():
    assert sc._checks_watched(FRI_SESSION) is True
    assert sc._checks_watched(THU_LATE) is False
    assert sc._checks_watched(FRI_EARLY) is False
    assert sc._checks_watched(SAT) is False


def test_an_unverified_day_keeps_the_freshness_rule(monkeypatch):
    monkeypatch.setattr(ms, "is_trading_day", lambda day: None)
    assert sc._checks_watched(SAT) is True


def test_off_hours_a_read_after_a_quiet_spell_serves_the_last_checks_at_once(monkeypatch, tmp_path):
    for now_ist in (THU_LATE, FRI_EARLY, SAT):
        calls, clock, gate = _patch(monkeypatch, tmp_path, now_ist)
        first = sc.session_today()
        assert len(calls) == 3
        clock.t += 30 * 60   # the next probe, half an hour later; nobody read in between
        gate.clear()
        second = sc.session_today()
        assert len(calls) == 3, f"{now_ist:%a %H:%M}: the read measured the inputs again while it waited"
        assert second["checked_at"] == first["checked_at"]      # labelled with when it was measured
        gate.set()
        _join_refresh()
        assert len(calls) == 6                                  # one background read replaced it
        assert sc.session_today()["checked_at"] >= first["checked_at"]


def test_in_session_checks_older_than_the_stale_window_are_measured_while_the_read_waits(monkeypatch, tmp_path):
    calls, clock, _gate = _patch(monkeypatch, tmp_path, FRI_SESSION)
    sc.session_today()
    clock.t += sc.STALE_SECONDS + 1
    sc.session_today()
    assert len(calls) == 6

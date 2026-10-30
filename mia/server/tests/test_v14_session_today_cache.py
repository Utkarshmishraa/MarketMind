"""T-451 (02 FT-51, 03 V14): /session/today runs its slow checks concurrently and reuses them for 15 s.
T-1693: up to STALE_SECONDS old they are served at once while one background read replaces them."""
import sys
import threading
import time
from pathlib import Path
import pytest

pytestmark = pytest.mark.timing   # T-1709: asserts wall-clock time; the release gate runs it in the serial phase

AI_APP_ROOT = Path(__file__).resolve().parents[1]
for candidate in (AI_APP_ROOT,):
    if str(candidate) not in sys.path:
        sys.path.insert(0, str(candidate))

from src.controllers import news_controller, session_controller as sc  # noqa: E402
from src.core.swr import SWRCache  # noqa: E402
from src.services import ai_gateway  # noqa: E402

DELAY = 0.3


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def _patch(monkeypatch, tmp_path, calls, clock=None):
    lock = threading.Lock()

    def slow(name, value):
        def run(*_a):
            with lock:
                calls.append(name)
            time.sleep(DELAY)
            return value
        return run

    orchestrator = {"/health": {"platform": "healthy"}}
    monkeypatch.setattr(sc, "_inputs", SWRCache("session-today", sc._read_inputs, sc.CACHE_SECONDS,
                                                 lambda: sc._stale_seconds(), clock=clock or time.monotonic))
    monkeypatch.setattr(sc, "_base_dir", lambda: tmp_path / "session")
    monkeypatch.setattr(sc, "_orchestrator", lambda path: slow(path, orchestrator.get(path))())
    monkeypatch.setattr(news_controller.kite_auth_service, "get_status", slow("kite", {"tokenValid": True}))
    monkeypatch.setattr(ai_gateway, "status", slow("aiad", {"available": True}))


def test_checks_run_concurrently_total_time_is_about_the_slowest(monkeypatch, tmp_path):
    calls: list[str] = []
    _patch(monkeypatch, tmp_path, calls)
    started = time.monotonic()
    body = sc.session_today()
    elapsed = time.monotonic() - started
    assert sorted(calls) == ["/health", "aiad", "kite"]     # T-2122: no Orchestrator status read (no mode check)
    assert elapsed < DELAY * 2, f"3 checks of {DELAY}s took {elapsed:.2f}s (sequential would be {3 * DELAY}s)"
    statuses = {c["name"]: c["status"] for c in body["checks"]}
    assert statuses["Zerodha session"] == "PASS" and not any("trading mode" in n.lower() for n in statuses)


def test_two_calls_within_15_seconds_run_the_checks_once(monkeypatch, tmp_path):
    calls: list[str] = []
    _patch(monkeypatch, tmp_path, calls)
    first = sc.session_today()
    second = sc.session_today()
    assert len(calls) == 3
    assert first["checks"] == second["checks"]


def _join_refresh():
    for thread in threading.enumerate():
        if thread.name == "swr-session-today":
            thread.join(5)


def test_after_15_seconds_the_old_checks_are_served_at_once_and_refreshed_once_in_the_background(monkeypatch, tmp_path):
    calls: list[str] = []
    clock = Clock()
    _patch(monkeypatch, tmp_path, calls, clock)
    first = sc.session_today()
    clock.t += sc.CACHE_SECONDS + 1
    started = time.monotonic()
    second = sc.session_today()
    third = sc.session_today()
    elapsed = time.monotonic() - started
    assert elapsed < DELAY / 2, f"a stale read waited {elapsed:.2f}s for the checks (old: always waited {DELAY}s)"
    assert second["checked_at"] == first["checked_at"] == third["checked_at"]   # labelled with when it was measured
    _join_refresh()
    assert len(calls) == 6                                   # exactly one background refresh, not one per read
    assert sc.session_today()["checked_at"] >= first["checked_at"]


def test_checks_older_than_the_stale_window_are_measured_again_while_the_read_waits(monkeypatch, tmp_path):
    calls: list[str] = []
    clock = Clock()
    _patch(monkeypatch, tmp_path, calls, clock)
    monkeypatch.setattr(sc, "_stale_seconds", lambda: sc.STALE_SECONDS)   # in the watched hours (T-2298 test: outside)
    sc.session_today()
    clock.t += sc.STALE_SECONDS + 1
    started = time.monotonic()
    sc.session_today()
    assert time.monotonic() - started >= DELAY * 0.9
    assert len(calls) == 6


def test_confirmations_are_never_cached(monkeypatch, tmp_path):
    calls: list[str] = []
    _patch(monkeypatch, tmp_path, calls)
    assert sc.session_today()["confirmations"] == {}
    sc.session_confirm(sc.Confirmation(step="mode_check"))
    assert "mode_check" in sc.session_today()["confirmations"]
    assert len(calls) == 3

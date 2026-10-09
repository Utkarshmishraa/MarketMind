"""T-451 (02 FT-51, 03 V14): /session/today runs its slow checks concurrently and reuses them for 15 s."""
import sys
import threading
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
AI_APP_ROOT = Path(__file__).resolve().parents[1]
for candidate in (REPO_ROOT, AI_APP_ROOT):
    if str(candidate) not in sys.path:
        sys.path.insert(0, str(candidate))

from src.controllers import news_controller, session_controller as sc  # noqa: E402
from src.services import ai_gateway  # noqa: E402

DELAY = 0.3


def _patch(monkeypatch, tmp_path, calls):
    lock = threading.Lock()

    def slow(name, value):
        def run(*_a):
            with lock:
                calls.append(name)
            time.sleep(DELAY)
            return value
        return run

    orchestrator = {"/api/orchestrator/status": {"mode": "SHADOW"}, "/api/orchestrator/inbox": {"forwarding_enabled": False},
                    "/health": {"platform": "healthy"}}
    monkeypatch.setattr(sc, "_cache", {"at": None, "inputs": None})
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
    assert len(calls) == 5
    assert elapsed < DELAY * 2.5, f"5 checks of {DELAY}s took {elapsed:.2f}s (sequential would be {5 * DELAY}s)"
    statuses = {c["name"]: c["status"] for c in body["checks"]}
    assert statuses["Trading mode SHADOW"] == "PASS" and statuses["Zerodha session"] == "PASS"


def test_two_calls_within_15_seconds_run_the_checks_once(monkeypatch, tmp_path):
    calls: list[str] = []
    _patch(monkeypatch, tmp_path, calls)
    first = sc.session_today()
    second = sc.session_today()
    assert len(calls) == 5
    assert first["checks"] == second["checks"]


def test_checks_run_again_after_the_cache_expires(monkeypatch, tmp_path):
    calls: list[str] = []
    _patch(monkeypatch, tmp_path, calls)
    sc.session_today()
    sc._cache["at"] -= sc.CACHE_SECONDS + 1
    sc.session_today()
    assert len(calls) == 10


def test_confirmations_are_never_cached(monkeypatch, tmp_path):
    calls: list[str] = []
    _patch(monkeypatch, tmp_path, calls)
    assert sc.session_today()["confirmations"] == {}
    sc.session_confirm(sc.Confirmation(step="mode_check"))
    assert "mode_check" in sc.session_today()["confirmations"]
    assert len(calls) == 5

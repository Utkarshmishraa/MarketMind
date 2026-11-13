"""Suite-wide isolation for the server tests (T-160, T-170).

Root cause of both flakes: background threads and module-level state outlived the test that created them.

* ``create_app()`` starts the ticker-intelligence scanner unless ``PYTEST_CURRENT_TEST`` is set. That variable does not
  exist while pytest *collects* modules, so a module-level ``create_app()`` (test_data_explorer_endpoints.py) started it
  for the rest of the session; it called ``data_fetcher.fetch_candles`` from its own thread while test_market_data.py
  had patched ``_fetch_kite`` (T-170: "kite" recorded twice).
* ``market_feed`` (the read-only stored headlines, T-1257) keeps ``_state`` at module scope, and some tests change it.

Production behaviour is unchanged: these switches only apply to the test process.
"""

from __future__ import annotations

import copy
import os
import sys
import threading
from pathlib import Path

import pytest

# Must run before test modules are imported (collection), so module-level create_app() calls cannot start them.
os.environ["ENABLE_TICKER_SCANNER"] = "0"
os.environ["STARTUP_WARM_ENABLED"] = "false"   # T-3020: no start-up self-reads (test_t3020_startup_warm.py runs it)


def pytest_configure(config):
    # T-1733: this suite runs from core/broker (its own rootdir), so core/conftest.py's registration of the T-1709 marker
    # never loads here and the marked files warned 'unknown mark' (tests/ops/test_t1709_timing_marker.py)
    config.addinivalue_line("markers", "timing: asserts wall-clock time; the release gate runs the file in its serial phase")

AI_APP_ROOT = Path(__file__).resolve().parents[1]
MIA_ROOT = Path(__file__).resolve().parents[2]
for candidate in (MIA_ROOT, AI_APP_ROOT):
    if str(candidate) not in sys.path:
        sys.path.insert(0, str(candidate))

# T-1190: the test-process service token (this suite runs from core/broker, so core/conftest.py is not loaded).
import shared.observability.tests.service_token_setup  # noqa: E402,F401
from shared.observability.tests.kite_accounts_setup import one_kite_account  # noqa: E402,F401  (T-3391 autouse)
from src.services import broker_positions, market_feed  # noqa: E402

_BASELINE_STATE = copy.deepcopy(market_feed._state)

# Long-running service threads that must never run inside the test process.
_FORBIDDEN_THREADS = {"ticker-intelligence-scanner"}


def _restore_in_place(target: dict, baseline: dict) -> None:
    target.clear()
    target.update(copy.deepcopy(baseline))


@pytest.fixture(autouse=True)
def _isolate_server_background_state(monkeypatch):
    # Depending on monkeypatch makes this teardown run *before* monkeypatch undoes env/attribute patches.
    state = market_feed._state
    _restore_in_place(state, _BASELINE_STATE)   # each test may point DB_PATH at its own tmp database
    # T-963: the one per-IST-day instrument list is process state; each test starts with none cached.
    broker_positions._instrument_cache.clear()
    broker_positions._instrument_failures.clear()

    yield

    leaked = sorted(t.name for t in threading.enumerate() if t.name in _FORBIDDEN_THREADS)
    _restore_in_place(state, _BASELINE_STATE)
    assert not leaked, f"background threads outlived the test: {leaked}"


@pytest.fixture(autouse=True)
def _isolate_index_catalogue(monkeypatch, tmp_path):
    """T-2657: the last good index catalogue is process state and a disk copy; each test starts with neither (its own
    tmp store) and its background rebuild is joined before the next test."""
    from src.services.market_data import dashboard_market
    state = dashboard_market._catalogue_state
    state.update(version=None, result=None, worker=None)
    monkeypatch.setattr(dashboard_market, "_catalogue_path", lambda: tmp_path / "index_catalogue.json")
    yield
    if state["worker"] is not None:
        state["worker"].join(5)
    state.update(version=None, result=None, worker=None)


@pytest.fixture(autouse=True)
def _isolate_quote_batches():
    """T-2880: each dashboard quote batch's last answer is process state; each test starts with none kept."""
    from src.services.market_data import dashboard_market
    from src.core import http_clients
    dashboard_market.clear_quote_batches()
    http_clients.close_all()   # T-2996: a shared client made under one test's patched httpx.Client never leaks
    yield
    dashboard_market.clear_quote_batches()
    http_clients.close_all()


@pytest.fixture(autouse=True)
def _no_tracker_login_nudge(monkeypatch):
    """T-914 / T-2122: a test login must never nudge a Tracker that happens to run on this machine; the sync request is a
    no-op unless a test restores it (tests/test_t914_tracker_login_sync.py)."""
    from src.services import kite_auth_service
    monkeypatch.setattr(kite_auth_service, "_post_tracker_sync_request", lambda base: None)


def _settle_session_inputs() -> None:
    """Join every Session-checks input load still in flight, then drop what is held."""
    from src.controllers import session_controller
    for t in [t for t in threading.enumerate() if t.name.startswith("swr-session-today")]:
        t.join(10)
    alive = sorted(t.name for t in threading.enumerate() if t.name.startswith("swr-session-today"))
    assert not alive, f"Session-checks input loads still running after 10 s: {alive}"
    session_controller._inputs.clear()


@pytest.fixture(autouse=True)
def _isolate_session_inputs():
    """T-3321 (nightly b15ac7c0, 12 Nov 2026: test_t3257's off-hours read measured nothing): a load of the Session checks'
    inputs started by one test (the app start's warm_inputs, or a stale read's background refresh) finished inside the
    next test, after its clear(), and stored its answer stamped with that test's pinned clock, so the next read was
    served it as fresh. Each test now starts and ends with no such load in flight and nothing held."""
    _settle_session_inputs()
    yield
    _settle_session_inputs()


@pytest.fixture(autouse=True)
def _own_kite_limiter_dir(monkeypatch, tmp_path):
    """T-3441: a Kite 429 now rests the key in its shared slot file; each test keeps its slots (and any rest it causes)
    in its own folder, never the temp folder another test or a running service shares."""
    monkeypatch.setenv("MIA_KITE_LIMITER_DIR", str(tmp_path / "kite-limiter"))

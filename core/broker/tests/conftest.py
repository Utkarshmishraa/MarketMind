"""Suite-wide isolation for the server tests (T-160, T-170).

Root cause of both flakes: background threads and module-level news state outlived the test that created them.

* ``create_app()`` starts the ticker-intelligence scanner and the news ingestion scheduler unless
  ``PYTEST_CURRENT_TEST`` is set. That variable does not exist while pytest *collects* modules, so a module-level
  ``create_app()`` (test_data_explorer_endpoints.py) started both for the rest of the session. The scanner called
  ``data_fetcher.fetch_candles`` from its own thread while test_market_data.py had patched ``_fetch_kite`` (T-170:
  "kite" recorded twice); the scheduler ran real network refreshes and published into whichever app's EventBus was
  registered last (T-160).
* ``GET /news`` starts a ``market-news-refresh`` thread. When it finished during a later test it published through
  the earlier app's EventBus, whose JSONL sink reads ``EVENT_LOG_PATH`` lazily, so another test's snapshot
  (sourceCount 18) landed in test_event_sinks' log. ``market_feed`` also keeps ``_state``, the publisher and the DB
  bootstrap flag at module scope, and some tests mutate them in place.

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
os.environ["ENABLE_NEWS_INGESTION"] = "0"
os.environ["ENABLE_NEWS_INGESTION_SCHEDULER"] = "0"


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
from src.services import broker_positions, market_feed  # noqa: E402

_BASELINE_STATE = copy.deepcopy(market_feed._state)
_BASELINE_SCHEDULER_STATE = copy.deepcopy(market_feed._ingestion_scheduler_state)

# Long-running service threads that must never run inside the test process.
_FORBIDDEN_THREADS = {"ticker-intelligence-scanner", "market-news-ingestion-scheduler"}
_NEWS_REFRESH_THREAD = "market-news-refresh"


def _restore_in_place(target: dict, baseline: dict) -> None:
    target.clear()
    target.update(copy.deepcopy(baseline))


@pytest.fixture(autouse=True)
def _isolate_server_background_state(monkeypatch):
    # Depending on monkeypatch makes this teardown run *before* monkeypatch undoes env/attribute patches, so a
    # straggler is drained while the test's own EVENT_LOG_PATH / DB_PATH are still in place.
    state = market_feed._state
    scheduler_state = market_feed._ingestion_scheduler_state
    _restore_in_place(state, _BASELINE_STATE)
    _restore_in_place(scheduler_state, _BASELINE_SCHEDULER_STATE)
    market_feed._ingestion_event_publisher = None
    market_feed._ensure_db_done = False  # each test may point DB_PATH at its own tmp database
    # T-963: the one per-IST-day instrument list is process state; each test starts with none cached.
    broker_positions._instrument_cache.clear()
    broker_positions._instrument_failures.clear()

    yield

    # Drop the publisher first so a refresh this test started cannot publish anywhere, then wait for it to end.
    market_feed._ingestion_event_publisher = None
    for thread in threading.enumerate():
        if thread.name == _NEWS_REFRESH_THREAD:
            thread.join(timeout=60)
    leaked = sorted(t.name for t in threading.enumerate() if t.name in _FORBIDDEN_THREADS | {_NEWS_REFRESH_THREAD})
    _restore_in_place(state, _BASELINE_STATE)
    _restore_in_place(scheduler_state, _BASELINE_SCHEDULER_STATE)
    market_feed._ingestion_event_publisher = None
    market_feed._ensure_db_done = False
    assert not leaked, f"background threads outlived the test: {leaked}"


@pytest.fixture(autouse=True)
def _no_tracker_login_nudge(monkeypatch):
    """T-914 / T-2122: a test login must never nudge a Tracker that happens to run on this machine; the sync request is a
    no-op unless a test restores it (tests/test_t914_tracker_login_sync.py)."""
    from src.services import kite_auth_service
    monkeypatch.setattr(kite_auth_service, "_post_tracker_sync_request", lambda base: None)

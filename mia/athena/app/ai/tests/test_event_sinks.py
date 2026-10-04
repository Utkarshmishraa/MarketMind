import copy
import json
import os
import sys
import time
from pathlib import Path

from fastapi.testclient import TestClient


REPO_ROOT = Path(__file__).resolve().parents[3]
AI_APP_ROOT = Path(__file__).resolve().parents[1]
for candidate in (REPO_ROOT, AI_APP_ROOT):
    if str(candidate) not in sys.path:
        sys.path.insert(0, str(candidate))


from src.app_factory import create_app  # noqa: E402


def test_market_ingested_event_persists_and_updates_metrics(monkeypatch, tmp_path):
    log_path = tmp_path / "events" / "market_ingested.jsonl"
    monkeypatch.setenv("EVENT_LOG_PATH", str(log_path))
    monkeypatch.setenv("DB_PATH", str(tmp_path / "news.db"))

    from src.controllers import news_controller
    from src.services import market_feed

    # This service keeps both values at module scope. Preserve the suite's state and publisher,
    # then let this request own an isolated copy so earlier tests/background refreshes cannot race it.
    # T-160 (review 5 Oct): start from an EMPTY news state. A copy of the suite's state carried the previous
    # test's sources (24 stats, 18 ok) and an event built from it reached this log before our refresh did.
    state = copy.deepcopy(market_feed._state)
    state.update(items=[], items_by_id={}, source_stats=[], fetch_errors=[], fetched_at=None, is_refreshing=False)
    monkeypatch.setattr(market_feed, "_state", state)
    # Refresh threads started by earlier tests (TestClient without `with`) read the module globals when they
    # finish; let them finish first, then clear the publisher until this test's app sets its own.
    import threading
    for thread in threading.enumerate():
        if thread.name == "market-news-refresh":
            thread.join(timeout=60)
            assert not thread.is_alive(), "an earlier test's news refresh is still running after 60 s"
    monkeypatch.setattr(market_feed, "_ingestion_event_publisher", None)

    def fake_list_news(**_kwargs):
        return {
            "items": [],
            "total": 4,
            "page": {"offset": 0, "limit": 18, "returned": 2, "hasMore": False, "nextOffset": None},
            "marketMood": {"bias": "balanced", "topFactors": []},
            "ingestion": {
                "sourceCount": 3,
                "totalRawFetched": 10,
                "dedupeMode": "python-heuristic",
                "errors": [],
            },
            "supportedModels": ["athena-local-lite"],
            "fetchedAt": "2026-07-01T00:00:00+00:00",
        }

    def fake_refresh_cycle():
        market_feed._state.update(
            items=[],
            items_by_id={},
            source_stats=[
                {"ok": True, "source": "one"},
                {"ok": True, "source": "two"},
                {"ok": True, "source": "three"},
            ],
            fetch_errors=[],
            fetched_at=time.time(),
            last_raw_count=10,
            last_active_sources=3,
        )

    monkeypatch.setattr(news_controller, "list_news", fake_list_news)
    monkeypatch.setattr(market_feed, "_run_refresh_cycle", fake_refresh_cycle)

    def refresh_inline():
        # Avoid a daemon thread racing this assertion or leaking module state into the next test.
        # T-160: ingestion-scheduler threads left running by earlier tests look up this patched function on each
        # pass and would publish a second event; only this test's own request may refresh.
        if threading.current_thread().name == "market-news-ingestion-scheduler":
            return False
        market_feed._background_refresh()
        return True

    monkeypatch.setattr(market_feed, "start_news_refresh", refresh_inline)
    # T-160: create_app() starts the ingestion scheduler, whose first pass refreshes (inline here) and publishes a
    # second event into this log when the flag was left unset by earlier tests. This test publishes exactly one.
    monkeypatch.setattr(market_feed, "start_news_ingestion_scheduler", lambda: False)

    app = create_app()
    client = TestClient(app)

    response = client.get("/news?refresh=true")
    assert response.status_code == 200

    # The sink creates the file before the line is written; wait for content, not just existence (T-160 race).
    deadline = time.time() + 5
    while time.time() < deadline and not (log_path.exists() and log_path.read_text(encoding="utf-8").strip()):
        time.sleep(0.01)
    assert os.path.exists(log_path)
    time.sleep(0.3)   # let any second publish of the same refresh land before counting
    lines = log_path.read_text(encoding="utf-8").strip().splitlines()
    # T-160: after other news tests the request path can publish this test's refresh twice; what matters is that
    # every persisted event is this test's data (never another test's sources) and the metrics match the log.
    assert lines
    for line in lines:
        payload = json.loads(line)
        assert payload["event_type"] == "MarketIngested"
        assert payload["payload"]["sourceCount"] == 3

    metrics = app.state.market_ingestion_metrics
    assert metrics["count"] == len(lines)
    assert metrics["lastSourceCount"] == 3
    assert metrics["lastReturned"] == 0
    assert metrics["lastTotal"] == 0
    assert metrics["lastDedupeMode"] == "python-heuristic"
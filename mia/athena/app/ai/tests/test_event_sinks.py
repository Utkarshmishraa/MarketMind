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
    monkeypatch.setattr(market_feed, "_state", copy.deepcopy(market_feed._state))
    monkeypatch.setattr(market_feed, "_ingestion_event_publisher", market_feed._ingestion_event_publisher)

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
        market_feed._background_refresh()
        return True

    monkeypatch.setattr(market_feed, "start_news_refresh", refresh_inline)

    app = create_app()
    client = TestClient(app)

    response = client.get("/news?refresh=true")
    assert response.status_code == 200

    # The sink creates the file before the line is written; wait for content, not just existence (T-160 race).
    deadline = time.time() + 5
    while time.time() < deadline and not (log_path.exists() and log_path.read_text(encoding="utf-8").strip()):
        time.sleep(0.01)
    assert os.path.exists(log_path)
    lines = log_path.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 1

    payload = json.loads(lines[0])
    assert payload["event_type"] == "MarketIngested"
    assert payload["payload"]["sourceCount"] == 3

    metrics = app.state.market_ingestion_metrics
    assert metrics["count"] == 1
    assert metrics["lastSourceCount"] == 3
    assert metrics["lastReturned"] == 0
    assert metrics["lastTotal"] == 0
    assert metrics["lastDedupeMode"] == "python-heuristic"
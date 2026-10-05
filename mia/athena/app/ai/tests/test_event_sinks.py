import json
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

    from src.controllers import knowledge_controller, news_controller
    from src.services import market_feed

    # T-160: tests/conftest.py resets market_feed's module state and publisher before each test, keeps the
    # scanner/news scheduler out of the test process and drains refresh threads before later tests run.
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
        # Refresh synchronously so no daemon thread races the assertions or outlives the test.
        market_feed._background_refresh()
        return True

    # knowledge_controller imported start_news_refresh by name; the route uses that binding.
    monkeypatch.setattr(market_feed, "start_news_refresh", refresh_inline)
    monkeypatch.setattr(knowledge_controller, "start_news_refresh", refresh_inline)
    monkeypatch.setattr(market_feed, "start_news_ingestion_scheduler", lambda: False)

    app = create_app()
    with TestClient(app) as client:
        response = client.get("/news?refresh=true")
    assert response.status_code == 200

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

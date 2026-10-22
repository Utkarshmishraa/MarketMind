import os
import sys
import time
from pathlib import Path


AI_APP_ROOT = Path(__file__).resolve().parents[1]
for candidate in (AI_APP_ROOT,):
    if str(candidate) not in sys.path:
        sys.path.insert(0, str(candidate))


from src.services import market_feed  # noqa: E402


def _fake_item(item_id: str) -> dict:
    return {
        "id": item_id,
        "title": "Sample",
        "description": "Sample desc",
        "source": "Source A | Source B",
        "publishedAt": "2026-07-01T00:00:00+00:00",
        "signal": "BUY",
        "confidence": 0.8,
        "tickers": ["NIFTY50"],
        "region": "IN",
        "marketCapBucket": "LARGE",
        "sectors": ["Macro"],
        "macroFactors": ["rate-cycle"],
        "verification": {"verified": True, "sources": ["A", "B"], "sourceCount": 2, "clusterSize": 2},
        "rankScore": 88.0,
        "whyThisCall": "Strong signal",
        "aiPreview": {"model": "server-local-lite", "runId": "run-1", "keyTakeaways": ["k1"]},
    }


def test_refresh_persists_to_db_and_metrics_report_size(monkeypatch, tmp_path):
    db_path = tmp_path / "news.db"
    monkeypatch.setenv("DB_PATH", str(db_path))
    monkeypatch.setattr(market_feed, "_ensure_db_done", False)
    monkeypatch.setenv("MARKETMIND_NEWS_WRITER", "server")  # T-1159: the old collector runs only as the rollback writer

    # Reset in-memory state for deterministic assertions.
    market_feed._state["fetched_at"] = None
    market_feed._state["items"] = []
    market_feed._state["items_by_id"] = {}
    market_feed._state["source_stats"] = []
    market_feed._state["fetch_errors"] = []
    market_feed._state["refresh_count"] = 0

    fake_sources = [
        {"id": "in-test-1", "name": "IN Test 1", "url": "x", "region": "IN"},
        {"id": "in-test-2", "name": "IN Test 2", "url": "y", "region": "IN"},
    ]
    monkeypatch.setattr(market_feed, "FREE_NEWS_SOURCES", fake_sources)

    def fake_fetch_source(_source):
        publisher = "Publisher A" if _source["id"] == "in-test-1" else "Publisher B"
        return [
            {
                "id": f"raw-{_source['id']}",
                "title": "Choice Mutual Fund launches Nifty 50 and Nifty Next 50 index fund NFO",
                "description": "Nifty rally",
                "link": "x",
                "source": _source["name"],
                "supportingSources": [_source["name"], publisher, "Publisher C"],
                "sourceEvidence": [publisher, "Publisher C", "Publisher D"],
                "sourceId": _source["id"],
                "publishedAt": "2026-07-01T00:00:00+00:00",
                "region": "IN",
                "tickers": ["NIFTY50"],
                "macroFactors": ["rate-cycle"],
                "marketCapBucket": "LARGE",
            }
        ], {"sourceId": _source["id"], "source": _source["name"], "region": "IN", "totalFetched": 1, "ok": True}, []

    monkeypatch.setattr(market_feed, "_fetch_source", fake_fetch_source)

    state = market_feed.refresh_cache(force=True)
    metrics = market_feed.get_metrics()

    assert len(state["items"]) >= 1
    assert os.path.exists(db_path)
    assert metrics["db"]["sizeBytes"] > 0
    assert metrics["db"]["records"] >= 1


def test_persistence_is_for_history_not_offline_serving(monkeypatch, tmp_path):
    db_path = tmp_path / "news-history.db"
    monkeypatch.setenv("DB_PATH", str(db_path))
    monkeypatch.setattr(market_feed, "_ensure_db_done", False)

    market_feed._state["fetched_at"] = time.time()
    market_feed._state["items"] = []
    market_feed._state["items_by_id"] = {}

    market_feed._persist_snapshot([_fake_item("raw-history-1")], [], [])

    # Live-only runtime: if not present in current refresh cache, detail should not be served.
    detail = market_feed.get_news_item(item_id="raw-history-1", force=False)
    assert detail is None

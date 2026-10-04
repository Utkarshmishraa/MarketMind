import sys
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[3]
AI_APP_ROOT = Path(__file__).resolve().parents[1]
for candidate in (REPO_ROOT, AI_APP_ROOT):
    if str(candidate) not in sys.path:
        sys.path.insert(0, str(candidate))


from src.services.knowledge_repository import project_market_knowledge_from_snapshot  # noqa: E402
from src.services.rag_repository import get_metrics, list_documents, search_knowledge  # noqa: E402


def _snapshot():
    return {
        "items": [
            {
                "id": "rag-1",
                "title": "Reliance sees breakout on strong volume",
                "description": "Volume confirmation and support hold suggest a bullish continuation.",
                "source": "Moneycontrol",
                "publishedAt": "2026-07-01T00:00:00+00:00",
                "signal": "BUY",
                "confidence": 0.84,
                "tickers": ["RELIANCE"],
                "region": "IN",
                "marketCapBucket": "LARGE",
                "macroFactors": ["volume", "breakout"],
                "verification": {"sources": ["Moneycontrol", "Economic Times"], "sourceCount": 2, "clusterSize": 2},
                "rankScore": 90.1,
                "whyThisCall": "Breakout confirmed by volume and trend strength.",
                "aiPreview": {"keyTakeaways": ["Volume above average", "Trend intact"]},
            }
        ],
        "fetched_at": "2026-07-01T00:00:00+00:00",
    }


def test_rag_indexing_is_idempotent_and_searchable(monkeypatch, tmp_path):
    import src.services.rag_repository as rag_repository

    monkeypatch.setenv("DB_PATH", str(tmp_path / "news.db"))
    monkeypatch.setattr(rag_repository, "_BOOTSTRAPPED", False)
    monkeypatch.setattr(rag_repository, "_FTS_ENABLED", False)

    first = project_market_knowledge_from_snapshot(_snapshot())
    second = project_market_knowledge_from_snapshot(_snapshot())

    assert first["snapshotSize"] == 1
    assert second["snapshotSize"] == 1

    result = search_knowledge("breakout volume", symbol="RELIANCE", limit=5)
    metrics = get_metrics()
    docs = list_documents(limit=10, symbol="RELIANCE")

    assert result["count"] == 2
    assert result["results"][0]["symbol"] == "RELIANCE"
    assert result["results"][0]["citations"]
    assert metrics["documents"]["count"] == 2
    assert metrics["documents"]["chunks"] >= 1
    assert docs["count"] == 2

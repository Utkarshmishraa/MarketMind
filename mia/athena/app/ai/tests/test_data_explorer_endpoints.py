import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient


REPO_ROOT = Path(__file__).resolve().parents[3]
AI_APP_ROOT = Path(__file__).resolve().parents[1]
for candidate in (REPO_ROOT, AI_APP_ROOT):
    if str(candidate) not in sys.path:
        sys.path.insert(0, str(candidate))

from src.app_factory import create_app


@pytest.fixture
def client():
    # T-170: built per test, never at import. create_app() at collection time (no PYTEST_CURRENT_TEST yet)
    # started the ticker scanner and news scheduler threads for the whole session.
    with TestClient(create_app()) as test_client:
        yield test_client


def test_knowledge_documents_route_returns_service_payload(monkeypatch, client):
    from src.services import knowledge_client as rag_repository

    monkeypatch.setattr(
        rag_repository,
        "list_documents",
        lambda limit=20, symbol=None, source_type=None: {
            "count": 1,
            "items": [
                {
                    "documentId": "doc-1",
                    "sourceType": source_type or "ticker_snapshot",
                    "symbol": symbol or "RELIANCE",
                    "title": "Snapshot",
                }
            ],
            "limit": limit,
        },
    )

    res = client.get("/knowledge/documents?source_type=ticker_snapshot&limit=5")

    assert res.status_code == 200
    body = res.json()
    assert body["count"] == 1
    assert body["items"][0]["documentId"] == "doc-1"


def test_knowledge_metrics_route_returns_service_payload(monkeypatch, client):
    from src.services import knowledge_client as rag_repository

    monkeypatch.setattr(
        rag_repository,
        "get_metrics",
        lambda: {
            "documents": {
                "count": 12,
                "chunks": 42,
                "queryCacheEntries": 3,
                "latestIndexedAt": "2026-08-02T00:00:00Z",
                "sourceTypes": [],
            },
            "retrieval": {"ftsEnabled": True},
        },
    )

    res = client.get("/knowledge/metrics")

    assert res.status_code == 200
    body = res.json()
    assert body["documents"]["count"] == 12


def test_candle_report_route_returns_storage_report(monkeypatch, client):
    from src.services import candle_sync

    monkeypatch.setattr(
        candle_sync,
        "storage_report",
        lambda: {
            "generatedAt": "2026-08-02T00:00:00Z",
            "totalSymbols": 2,
            "totalSizeBytes": 2048,
            "noDataSymbols": 0,
            "sampleSize": 2,
            "symbols": [
                {"symbol": "INFY", "bars": 200},
                {"symbol": "SBIN", "bars": 180},
            ],
        },
    )

    res = client.get("/zerodha/candles/report")

    assert res.status_code == 200
    body = res.json()
    assert body["totalSymbols"] == 2
    assert len(body["symbols"]) == 2

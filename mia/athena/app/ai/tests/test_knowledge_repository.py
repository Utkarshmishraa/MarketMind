import json
import sqlite3
import sys
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[3]
AI_APP_ROOT = Path(__file__).resolve().parents[1]
for candidate in (REPO_ROOT, AI_APP_ROOT):
    if str(candidate) not in sys.path:
        sys.path.insert(0, str(candidate))


from src.services.knowledge_repository import project_market_knowledge_from_snapshot  # noqa: E402


def _snapshot() -> dict:
    return {
        "fetched_at": "2026-07-30T09:00:00+00:00",
        "items": [
            {
                "id": "news-1",
                "title": "INFY sees fresh demand after strong quarterly outlook",
                "publishedAt": "2026-07-30T09:00:00+00:00",
                "signal": "BREAKOUT",
                "confidence": 0.91,
                "tickers": ["INFY"],
                "source": "Publisher A | Publisher B",
                "verification": {"sources": ["Publisher A", "Publisher B"], "sourceCount": 2},
                "macroFactors": ["earnings", "guidance"],
                "whyThisCall": "Multiple sources point to a constructive setup.",
                "summaryParts": ["Demand is improving.", "Guidance is supportive."],
            }
        ],
    }


def test_project_market_knowledge_is_idempotent(monkeypatch, tmp_path):
    db_path = tmp_path / "news.db"
    monkeypatch.setenv("DB_PATH", str(db_path))

    first = project_market_knowledge_from_snapshot(_snapshot())
    second = project_market_knowledge_from_snapshot(_snapshot())

    assert first["eventsUpserted"] == 1
    assert second["eventsUpserted"] == 1

    with sqlite3.connect(db_path) as conn:
        event_rows = conn.execute("SELECT COUNT(1) FROM market_events").fetchone()[0]
        stock_rows = conn.execute("SELECT COUNT(1) FROM stock_objects").fetchone()[0]
        event_count, latest_signal, latest_summary = conn.execute(
            "SELECT event_count, latest_signal, latest_summary FROM stock_objects WHERE symbol = ?",
            ("INFY",),
        ).fetchone()
        payload = conn.execute("SELECT payload_json FROM market_events WHERE symbol = ?", ("INFY",)).fetchone()[0]

    assert event_rows == 1
    assert stock_rows == 1
    assert event_count == 1
    assert latest_signal == "BREAKOUT"
    assert "Demand is improving" in latest_summary
    assert json.loads(payload)["company"] == "INFY"

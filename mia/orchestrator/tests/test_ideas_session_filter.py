"""MIA-T-103: ideas can be read by IST trading date (SIMULATED rows)."""
import json
from pathlib import Path

from orchestrator.ideas.store import IdeaStore


def test_ideas_filter_by_opened_session(tmp_path: Path):
    store = IdeaStore(tmp_path / "ideas.sqlite3", "LIVE")
    store.initialize()
    with store.connect() as conn:
        for idea_id, session, entry in (("a", "2026-09-30", "2026-09-30T04:00:00+00:00"),
                                        ("b", "2026-10-01", "2026-10-01T04:00:00+00:00"),
                                        ("c", "2026-10-01", "2026-10-01T05:00:00+00:00")):
            conn.execute("INSERT INTO ideas (idea_id, mode, status, opened_session, entry_at, updated_at, payload_json) "
                         "VALUES (?,?,?,?,?,?,?)", (idea_id, "LIVE", "OPEN", session, entry, entry,
                                                    json.dumps({"idea_id": idea_id, "note": "SIMULATED"})))
        conn.commit()
    assert [i["idea_id"] for i in store.ideas(session="2026-10-01")] == ["c", "b"]
    assert [i["idea_id"] for i in store.ideas(session="2026-10-01", status="OPEN", limit=1)] == ["c"]
    assert len(store.ideas()) == 3


def test_provider_rows_explain_role_and_closed_market(monkeypatch, tmp_path: Path):
    from datetime import datetime, timezone

    from fastapi.testclient import TestClient

    from orchestrator import api
    from orchestrator.session import MarketSession, MarketSessionEngine
    from orchestrator.tests.test_runtime import make_settings

    settings = make_settings(tmp_path / "o.sqlite3", insight=False)
    monkeypatch.setattr(api, "load_settings", lambda: settings)
    monkeypatch.setattr(MarketSessionEngine, "current_session", lambda self, now=None: MarketSession.CLOSED)
    with TestClient(api.create_app()) as client:
        from orchestrator.contracts import DataStatus, Source
        from orchestrator.storage import Repository
        Repository(settings.database_path).set_provider_health(
            Source.ZERODHA, configured=True, status=DataStatus.STALE, attempted_at=datetime.now(timezone.utc),
            error_count=1, last_error="Source quote is older than the configured freshness limit")
        rows = client.get("/api/orchestrator/providers").json()
    zerodha = next(r for r in rows if r["source"] == "ZERODHA")
    assert zerodha["role"] == "direct broker feed (Kite)" and zerodha["market_session"] == "CLOSED"
    assert "not an outage" in zerodha["interpretation"]

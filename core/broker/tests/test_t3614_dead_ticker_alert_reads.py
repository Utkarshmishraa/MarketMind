"""T-3614 (15 Nov 2026, from T-3610): the broker's alert recommendations and signal feedback read the ticker alerts the
retired scanner wrote, so nothing fed them and no page called them. They are deleted with the feedback store; the
one-signal level sheet (POST /wealth/recommendations/single) and the strategy performance read stay."""
import sqlite3
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
RETIRED = {
    ("GET", "/wealth/recommendations"), ("GET", "/wealth/recommendations/{symbol}"),
    ("GET", "/wealth/signals/feedback"), ("POST", "/wealth/signals/feedback"),
}


@pytest.fixture(scope="module")
def routes():
    from src.app_factory import create_app

    return {(method.upper(), path) for path, ops in create_app().openapi()["paths"].items() for method in ops}


def test_the_dead_alert_reads_are_gone(routes):
    assert not RETIRED & routes
    assert {("POST", "/wealth/recommendations/single"), ("GET", "/wealth/signals/performance")} <= routes
    from src.services import recommendation_service

    assert not hasattr(recommendation_service, "recommendations_for_recent_alerts")
    assert callable(recommendation_service.get_strategy_performance)
    assert not (ROOT / "src" / "services" / "signal_feedback_service.py").exists()
    for name in ("api/wealth_routes.py", "services/recommendation_service.py"):   # the table's last readers
        assert "ticker_alerts" not in (ROOT / "src" / name).read_text(encoding="utf-8"), name


def test_the_feedback_store_is_dropped(tmp_path, monkeypatch):
    db = tmp_path / "news.db"
    with sqlite3.connect(db) as conn:   # a store from before: migration 1 made signal_feedback
        conn.execute("CREATE TABLE signal_feedback (id INTEGER PRIMARY KEY, signal_id INTEGER NOT NULL, "
                     "signal_type TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL DEFAULT '')")
    monkeypatch.setenv("DB_PATH", str(db))
    from src.services import wealth_db

    wealth_db.ensure_wealth_schema()
    with sqlite3.connect(db) as conn:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert "signal_feedback" not in tables
    assert "strategy_performance" in tables

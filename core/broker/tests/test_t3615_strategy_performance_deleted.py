"""T-3615 (15 Nov 2026): nothing ever wrote strategy_performance (0 rows live), so GET /wealth/signals/performance and
the level sheet's strategy statistics always read empty. The route, the reads and the table are deleted."""
import sqlite3

from src.services import recommendation_service, wealth_db


def test_the_route_and_reads_are_gone():
    from src.app_factory import create_app

    paths = create_app().openapi()["paths"]
    assert "/wealth/signals/performance" not in paths
    assert "/wealth/recommendations/single" in paths
    assert not hasattr(recommendation_service, "get_strategy_performance")
    assert not hasattr(recommendation_service, "_get_strategy_perf")


def test_an_existing_store_loses_the_table(tmp_path, monkeypatch):
    db = tmp_path / "news.db"
    with sqlite3.connect(db) as conn:   # a store from before: migration 1 made strategy_performance
        conn.execute("CREATE TABLE strategy_performance (strategy_name TEXT PRIMARY KEY)")
    monkeypatch.setenv("DB_PATH", str(db))
    wealth_db.ensure_wealth_schema()
    with sqlite3.connect(db) as conn:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert "strategy_performance" not in tables

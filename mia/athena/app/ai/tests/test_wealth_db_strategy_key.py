import sqlite3

from src.services import wealth_db


def _columns(path):
    with sqlite3.connect(path) as conn:
        return {row[1] for row in conn.execute("PRAGMA table_info(strategy_performance)")}


def test_old_signal_type_key_is_renamed(tmp_path, monkeypatch):
    path = tmp_path / "news.db"
    with sqlite3.connect(path) as conn:
        conn.execute("CREATE TABLE strategy_performance (signal_type TEXT PRIMARY KEY, total_trades INTEGER NOT NULL DEFAULT 0)")
    monkeypatch.setenv("DB_PATH", str(path))
    monkeypatch.setattr(wealth_db, "_migrated", False)
    wealth_db.ensure_wealth_schema()
    assert "strategy_name" in _columns(path) and "signal_type" not in _columns(path)


def test_new_database_uses_strategy_name(tmp_path, monkeypatch):
    path = tmp_path / "news.db"
    monkeypatch.setenv("DB_PATH", str(path))
    monkeypatch.setattr(wealth_db, "_migrated", False)
    wealth_db.ensure_wealth_schema()
    assert "strategy_name" in _columns(path)
    with sqlite3.connect(path) as conn:
        conn.execute("INSERT INTO strategy_performance (strategy_name, total_trades) VALUES ('BREAKOUT', 3)")
        assert conn.execute("SELECT total_trades FROM strategy_performance WHERE strategy_name='BREAKOUT'").fetchone()[0] == 3

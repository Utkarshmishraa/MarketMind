"""T-2590 (owner 1 Nov 2026): the manual-holdings import is deleted; Kite holdings show by themselves.

Fails on the old code: the server answered GET/PUT /zerodha/holdings/manual and POST /zerodha/holdings/import, and
its schema stopped at version 2 with the manual_holdings tables in place.
"""
from __future__ import annotations

import sqlite3

from fastapi.routing import iter_route_contexts  # FastAPI >= 0.137 keeps included routers as a tree

from src.app_factory import create_app
from src.services import wealth_db


def _paths() -> set[str]:
    return {route.path for route in iter_route_contexts(create_app().routes)}


def test_the_server_has_no_manual_holdings_route():
    paths = _paths()
    assert "/zerodha/holdings/manual" not in paths
    assert "/zerodha/holdings/import" not in paths
    assert not any("holdings/manual" in path for path in paths)
    assert "/zerodha/holdings" in paths   # the Kite holdings read stays


def test_migration_3_drops_the_manual_holdings_tables(tmp_path, monkeypatch):
    database = tmp_path / "news.db"
    conn = sqlite3.connect(database)
    for statement in wealth_db._MANUAL_HOLDINGS_SQL.read_text(encoding="utf-8").split(";"):
        if statement.strip():
            conn.execute(statement)
    conn.execute("PRAGMA user_version = 2")
    conn.commit()
    conn.close()
    monkeypatch.setenv("DB_PATH", str(database))

    wealth_db.ensure_wealth_schema()

    conn = wealth_db.connect_db(str(database))
    try:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 4   # T-3614: migration 4 drops signal_feedback
        tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    finally:
        conn.close()
    assert not tables & {"manual_holdings", "manual_holdings_meta"}


def test_a_new_database_ends_without_the_manual_holdings_tables(tmp_path, monkeypatch):
    database = tmp_path / "empty.db"
    monkeypatch.setenv("DB_PATH", str(database))

    wealth_db.ensure_wealth_schema()

    conn = wealth_db.connect_db(str(database))
    try:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 4   # T-3614: migration 4 drops signal_feedback
        tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    finally:
        conn.close()
    assert {"backtest_runs", "strategy_performance"} <= tables
    assert not tables & {"manual_holdings", "manual_holdings_meta"}

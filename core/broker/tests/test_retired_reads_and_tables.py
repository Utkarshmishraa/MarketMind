"""The broker's retired reads stay gone and its store drops their tables (one file per behaviour; merged 17 Nov 2026
from the ticket files of T-2590, T-3119, T-3610, T-3614 and T-3615).

* T-2590 (owner 1 Nov 2026): the manual-holdings import is deleted; Kite holdings show by themselves.
* T-3119: /news no longer carries the retired uncited summary; a story's computed lines stay, marked as no model's.
* T-3610 (owner 14 Nov 2026): the VADER headline sentiment and the ticker scanner are deleted; news labels have one
  owner, the AI service's news store. The stock list is market-data's GET /api/market/stocks, the research scan the
  ideas service's POST /api/ideas/list/scan and GET /api/ideas/list/status.
* T-3614 (15 Nov 2026): the alert recommendations and signal feedback read only the retired scanner's alerts; they are
  deleted with the feedback store; the one-signal level sheet (POST /wealth/recommendations/single) stays.
* T-3615 (15 Nov 2026): nothing wrote strategy_performance, so its route, reads and table are deleted.

The store checks are data integrity: an existing store loses each dropped table and a new one never gets it.
"""
from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from fastapi.routing import iter_route_contexts  # FastAPI >= 0.137 keeps included routers as a tree

ROOT = Path(__file__).resolve().parents[1]

RETIRED = {
    # T-3610: the VADER sentiment and the ticker scanner
    ("POST", "/wealth/sentiment/analyse"), ("GET", "/wealth/sentiment/latest"),
    ("GET", "/tickers/alerts"), ("GET", "/tickers/alerts/stream"), ("GET", "/tickers/crossovers"),
    ("GET", "/tickers/{symbol}/analysis"), ("GET", "/tickers/watchlist"), ("POST", "/tickers/watchlist"),
    ("DELETE", "/tickers/watchlist/{symbol}"), ("POST", "/tickers/maintenance/reset-history"),
    ("GET", "/tickers/universe"), ("GET", "/tickers/scan/status"), ("POST", "/tickers/scan/run"),
    ("POST", "/tickers/universe/sync"),
    # T-3614: the alert recommendations and signal feedback
    ("GET", "/wealth/recommendations"), ("GET", "/wealth/recommendations/{symbol}"),
    ("GET", "/wealth/signals/feedback"), ("POST", "/wealth/signals/feedback"),
    # T-3615: the strategy statistics nothing wrote
    ("GET", "/wealth/signals/performance"),
}


@pytest.fixture(scope="module")
def routes():
    from src.app_factory import create_app
    return {(method.upper(), path) for path, ops in create_app().openapi()["paths"].items() for method in ops}


def _schema_version_and_tables(database: Path) -> tuple[int, set[str]]:
    from src.services import wealth_db
    conn = wealth_db.connect_db(str(database))
    try:
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    finally:
        conn.close()
    return version, tables


def test_the_retired_routes_are_gone_and_the_kept_reads_stay(routes):
    assert not RETIRED & routes
    assert not any(path.startswith("/tickers/") for _method, path in routes)
    assert ("POST", "/wealth/recommendations/single") in routes
    from src.app_factory import create_app
    paths = {route.path for route in iter_route_contexts(create_app().routes)}
    assert "/zerodha/holdings/manual" not in paths and "/zerodha/holdings/import" not in paths   # T-2590 write routes
    assert not any("holdings/manual" in path for path in paths)
    assert "/zerodha/holdings" in paths   # the Kite holdings read stays


def test_the_retired_code_is_left_nowhere():
    from src.controllers import news_controller
    from src.core.settings import get_settings
    from src.services import recommendation_service
    from src.services.signal_params import SIGNAL_PARAMS
    assert not hasattr(news_controller, "ws_scan_status") and hasattr(news_controller, "ws_portfolio")
    assert not (ROOT / "src" / "services" / "sentiment_collector.py").exists()
    for req in (ROOT / "requirements.txt", ROOT.parent / "requirements" / "runtime.lock.txt"):
        assert "vadersentiment" not in req.read_text(encoding="utf-8").lower()
    for gone in ("services/ticker_intelligence_service.py", "controllers/ticker_controller.py", "dto/ticker_dto.py",
                 "services/signal_feedback_service.py"):
        assert not (ROOT / "src" / gone).exists(), gone
    assert not hasattr(get_settings(), "scanner_enabled")
    assert "actionable_confidence_floor" not in SIGNAL_PARAMS   # the scanner's alert floors went with it
    for name in ("recommendations_for_recent_alerts", "get_strategy_performance", "_get_strategy_perf"):
        assert not hasattr(recommendation_service, name), name
    for name in ("api/wealth_routes.py", "services/recommendation_service.py"):   # ticker_alerts' last readers
        assert "ticker_alerts" not in (ROOT / "src" / name).read_text(encoding="utf-8"), name


def test_the_news_preview_is_computed_lines_only_and_the_contracts_carry_no_summary():
    from src.dto.news_dto import AiAnalysis, AiPreview
    from src.services.news_reader import source_preview
    preview = source_preview(["Economic Times", "Moneycontrol"])
    assert set(preview) == {"model", "runId", "keyTakeaways"} and preview["model"] == "NOT_RUN"
    assert "2 sources" in preview["keyTakeaways"][0]
    assert not {"status", "provider", "summary", "summarisedAt"} & set(AiPreview.model_fields)
    assert not {"provider", "summary"} & set(AiAnalysis.model_fields)


def _manual_holdings_store(conn):   # T-2590: a version-2 store with the manual-holdings tables
    from src.services import wealth_db
    for statement in wealth_db._MANUAL_HOLDINGS_SQL.read_text(encoding="utf-8").split(";"):
        if statement.strip():
            conn.execute(statement)
    conn.execute("PRAGMA user_version = 2")


def _feedback_store(conn):   # T-3614: a store from before: migration 1 made signal_feedback
    conn.execute("CREATE TABLE signal_feedback (id INTEGER PRIMARY KEY, signal_id INTEGER NOT NULL, "
                 "signal_type TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL DEFAULT '')")


def _performance_store(conn):   # T-3615: a store from before: migration 1 made strategy_performance
    conn.execute("CREATE TABLE strategy_performance (strategy_name TEXT PRIMARY KEY)")


@pytest.mark.parametrize("make_old_store", [_manual_holdings_store, _feedback_store, _performance_store])
def test_an_existing_store_loses_every_retired_table(tmp_path, monkeypatch, make_old_store):
    from src.services import wealth_db
    database = tmp_path / "news.db"
    conn = sqlite3.connect(database)
    make_old_store(conn)
    conn.commit()
    conn.close()
    monkeypatch.setenv("DB_PATH", str(database))
    wealth_db.ensure_wealth_schema()
    version, tables = _schema_version_and_tables(database)
    assert version == 5   # T-3615: migration 5 drops strategy_performance
    assert not tables & {"manual_holdings", "manual_holdings_meta", "signal_feedback", "strategy_performance"}
    if make_old_store is not _manual_holdings_store:   # a version-2 store skips migration 1 (backtest_runs)
        assert "backtest_runs" in tables


def test_a_new_store_never_gets_a_retired_table(tmp_path, monkeypatch):
    from src.services import wealth_db
    database = tmp_path / "empty.db"
    monkeypatch.setenv("DB_PATH", str(database))
    wealth_db.ensure_wealth_schema()
    version, tables = _schema_version_and_tables(database)
    assert version == 5
    assert "backtest_runs" in tables
    assert not tables & {"manual_holdings", "manual_holdings_meta", "signal_feedback", "strategy_performance"}

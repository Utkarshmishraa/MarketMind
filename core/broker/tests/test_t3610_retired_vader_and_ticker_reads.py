"""T-3610 (owner 14 Nov 2026, T-3611 step 9): the broker's VADER headline sentiment and the ticker reads nothing live
called are deleted; news labels have one owner, the AI service's news store (aiad.news.labels: UNKNOWN is never
NEUTRAL). What stays is what a live page reads: the instrument list (Charts, Market insight), the scan status (Dashboard,
System) and the research scan run (System)."""
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
RETIRED = {
    ("POST", "/wealth/sentiment/analyse"), ("GET", "/wealth/sentiment/latest"),
    ("GET", "/tickers/alerts"), ("GET", "/tickers/alerts/stream"), ("GET", "/tickers/crossovers"),
    ("GET", "/tickers/{symbol}/analysis"), ("GET", "/tickers/watchlist"), ("POST", "/tickers/watchlist"),
    ("DELETE", "/tickers/watchlist/{symbol}"), ("POST", "/tickers/maintenance/reset-history"),
}
KEPT = {("GET", "/tickers/universe"), ("GET", "/tickers/scan/status"), ("POST", "/tickers/scan/run"),
        ("POST", "/tickers/universe/sync")}


@pytest.fixture(scope="module")
def routes():
    from src.app_factory import create_app

    return {(method.upper(), path) for path, ops in create_app().openapi()["paths"].items() for method in ops}


def test_the_retired_routes_are_gone_and_the_live_ones_stay(routes):
    assert not RETIRED & routes
    assert KEPT <= routes
    from src.controllers import news_controller

    assert not hasattr(news_controller, "ws_scan_status") and hasattr(news_controller, "ws_portfolio")


def test_no_vader_code_or_dependency_is_left():
    assert not (ROOT / "src" / "services" / "sentiment_collector.py").exists()
    for req in (ROOT / "requirements.txt", ROOT.parent / "requirements" / "runtime.lock.txt"):
        assert "vadersentiment" not in req.read_text(encoding="utf-8").lower()
    import src.services.ticker_intelligence_service as tis

    for gone in ("list_ticker_alerts", "list_crossover_alerts", "scan_single_ticker", "get_sse_alerts_since",
                 "add_ticker_watchlist", "reset_ticker_history"):
        assert not hasattr(tis, gone), gone

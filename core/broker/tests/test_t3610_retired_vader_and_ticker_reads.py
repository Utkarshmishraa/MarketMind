"""T-3610 (owner 14 Nov 2026, T-3611 step 9): the broker's VADER headline sentiment and its ticker scanner are deleted;
news labels have one owner, the AI service's news store (aiad.news.labels: UNKNOWN is never NEUTRAL). The pages that
read the scanner moved to the owners: the stock list of Charts and Market insight is market-data's GET
/api/market/stocks (the Kite NSE instrument list), the research scan and its progress are the ideas service's
POST /api/ideas/list/scan and GET /api/ideas/list/status."""
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
RETIRED = {
    ("POST", "/wealth/sentiment/analyse"), ("GET", "/wealth/sentiment/latest"),
    ("GET", "/tickers/alerts"), ("GET", "/tickers/alerts/stream"), ("GET", "/tickers/crossovers"),
    ("GET", "/tickers/{symbol}/analysis"), ("GET", "/tickers/watchlist"), ("POST", "/tickers/watchlist"),
    ("DELETE", "/tickers/watchlist/{symbol}"), ("POST", "/tickers/maintenance/reset-history"),
    ("GET", "/tickers/universe"), ("GET", "/tickers/scan/status"), ("POST", "/tickers/scan/run"),
    ("POST", "/tickers/universe/sync"),
}


@pytest.fixture(scope="module")
def routes():
    from src.app_factory import create_app

    return {(method.upper(), path) for path, ops in create_app().openapi()["paths"].items() for method in ops}


def test_the_retired_routes_are_gone(routes):
    assert not RETIRED & routes
    assert not any(path.startswith("/tickers/") for _method, path in routes)
    from src.controllers import news_controller

    assert not hasattr(news_controller, "ws_scan_status") and hasattr(news_controller, "ws_portfolio")


def test_no_vader_or_ticker_scanner_code_is_left():
    assert not (ROOT / "src" / "services" / "sentiment_collector.py").exists()
    for req in (ROOT / "requirements.txt", ROOT.parent / "requirements" / "runtime.lock.txt"):
        assert "vadersentiment" not in req.read_text(encoding="utf-8").lower()
    for gone in ("services/ticker_intelligence_service.py", "controllers/ticker_controller.py", "dto/ticker_dto.py"):
        assert not (ROOT / "src" / gone).exists(), gone
    from src.core.settings import get_settings
    from src.services.signal_params import SIGNAL_PARAMS

    assert not hasattr(get_settings(), "scanner_enabled")
    assert "actionable_confidence_floor" not in SIGNAL_PARAMS   # the scanner's alert floors went with it

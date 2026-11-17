"""T-3745 (18 Nov 2026): day candles and prices in the broker come from Kite only.

Old behaviour each test fails on: ``data_fetcher`` tried the NSE website API (browser headers + cookie step), Yahoo
Finance, Stooq and the BSE website API, and without a Kite login asked those first; a Kite outage then wrote a 7-day
"no data" marker for every symbol; ``analyze_ticker`` retried Yahoo itself; the recommendation sheet read its price and
ATR from Yahoo; a company name was resolved through Yahoo's search API. Fake Kite, no network: any website or Yahoo
read fails the test.
"""

from __future__ import annotations

import ast
import json
import sys
import urllib.request
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.services import data_fetcher, insight_data_client, market_data_service, recommendation_service
from src.services import instrument_catalogue as ic
from src.services import offline_data_store

SRC = Path(__file__).resolve().parents[1] / "src"


def _rows(n: int = 30, start_day: int = 1) -> list[list]:
    return [[f"2026-01-{start_day + i:02d}T00:00:00+05:30", 100 + i, 103 + i, 99 + i, 101 + i, 1000 + i]
            for i in range(n)]


@pytest.fixture
def fake_kite(monkeypatch, tmp_path):
    """Kite logged in, one NSE equity RELIANCE (token 738561); every outside read fails the test."""
    state = {"logged_in": True, "rows": _rows(), "asked": [], "lists_fail": False}

    def no_network(*_a, **_k):
        raise AssertionError("T-3745: a website read was attempted")

    def catalogue(exchange, client=None):
        if state["lists_fail"]:
            raise RuntimeError("instrument list unreadable")
        if exchange == "NSE":
            return [{"tradingsymbol": "RELIANCE", "instrument_type": "EQ", "instrument_token": 738561,
                     "name": "RELIANCE INDUSTRIES"}]
        return []

    def historical(token, interval, start, end, *a, **k):
        state["asked"].append((token, interval))
        return state["rows"]

    monkeypatch.setattr(data_fetcher, "_CANDLE_DIR", tmp_path)
    monkeypatch.setattr(data_fetcher, "_kite_logged_in", lambda: state["logged_in"])
    monkeypatch.setattr(ic, "_fetch_catalogue", catalogue)
    ic._instrument_cache.clear()
    ic._instrument_failures.clear()
    monkeypatch.setattr(insight_data_client, "historical", historical)
    monkeypatch.setattr(urllib.request, "urlopen", no_network)
    monkeypatch.setitem(sys.modules, "yfinance", SimpleNamespace(Ticker=no_network, Search=no_network))
    yield state
    ic._instrument_cache.clear()
    ic._instrument_failures.clear()


def test_candles_come_from_kite_alone(fake_kite, tmp_path):
    out = data_fetcher.fetch_candles("RELIANCE")
    assert len(out) == 30 and out[0]["date"] == "2026-01-01" and out[-1]["close"] == 130
    assert fake_kite["asked"] == [(738561, "day")]
    assert json.loads((tmp_path / "candles_RELIANCE_day.json").read_text(encoding="utf-8"))[-1]["date"] == "2026-01-30"


def test_kite_not_logged_in_reads_nothing_else_and_writes_no_no_data_marker(fake_kite, tmp_path):
    """Old: without a login the NSE site, Yahoo, Stooq and BSE were asked, and all of them empty wrote the marker."""
    fake_kite["logged_in"] = False
    assert data_fetcher.fetch_candles("RELIANCE") == []
    assert not (tmp_path / "candles_RELIANCE_nodata.json").exists()
    fake_kite["logged_in"] = True                       # after the login the next read gets the bars at once
    assert len(data_fetcher.fetch_candles("RELIANCE")) == 30


def test_unreadable_instrument_lists_are_no_answer_about_the_symbol(fake_kite, tmp_path):
    fake_kite["lists_fail"] = True
    assert data_fetcher.fetch_candles("RELIANCE") == []
    assert not (tmp_path / "candles_RELIANCE_nodata.json").exists()


def test_a_symbol_kite_does_not_list_is_marked_no_data(fake_kite, tmp_path):
    assert data_fetcher.fetch_candles("NOSUCHCO") == []
    marker = json.loads((tmp_path / "candles_NOSUCHCO_nodata.json").read_text(encoding="utf-8"))
    assert marker["reason"] == "Kite has no day bars"
    assert fake_kite["asked"] == []


def test_a_company_name_is_matched_in_kites_instrument_list(fake_kite, monkeypatch):
    """Old: yfinance.Search resolved a broker's company name."""
    monkeypatch.setattr(offline_data_store, "resolve_symbol_by_name",
                        lambda name: ("RELIANCE", "NSE") if name == "RELIANCE INDUSTRIES LIMITED" else None)
    assert len(data_fetcher.fetch_candles("RELIANCE INDUSTRIES LIMITED")) == 30
    assert data_fetcher.fetch_candles("UNKNOWN COMPANY LIMITED") == []


def test_analysis_without_kite_bars_says_so_and_retries_nothing(fake_kite, monkeypatch):
    """Old: fewer than 20 bars retried Yahoo (.NS, then .BO) inside analyze_ticker."""
    from src.core.bounded_cache import BoundedCache
    monkeypatch.setattr(market_data_service, "_CACHE",
                        BoundedCache(market_data_service._CACHE_MAX_KEYS, market_data_service._CACHE_MAX_AGE_S))
    fake_kite["rows"] = _rows(12)
    out = market_data_service.analyze_ticker("RELIANCE", exchange="NSE")
    assert out["error"] == "insufficient_data" and out["dataPoints"] == 12


def test_a_missing_data_answer_is_not_held_off_market(monkeypatch):
    """A Kite logout at night must not freeze 'insufficient data' until the next pre-open."""
    from datetime import datetime, timezone
    from src.core.bounded_cache import BoundedCache
    from src.services import market_state_service as ms

    now = {"t": 1_000_000.0}
    cache = BoundedCache(10, market_data_service._CACHE_MAX_AGE_S, clock=lambda: now["t"])
    monkeypatch.setattr(market_data_service, "_CACHE", cache)
    monkeypatch.setattr(market_data_service.time, "time", lambda: now["t"])
    monkeypatch.setattr(ms, "settled_since", lambda now=None, *, day_bars=False: datetime.fromtimestamp(0, timezone.utc))
    cache.put("BAD", {"symbol": "BAD", "error": "insufficient_data"}, at=now["t"])
    cache.put("GOOD", {"symbol": "GOOD"}, at=now["t"])
    now["t"] += market_data_service._CACHE_TTL + 1
    assert market_data_service._cache_get("BAD") is None
    assert market_data_service._cache_get("GOOD") == {"symbol": "GOOD"}


def test_recommendation_levels_use_kite_day_bars(fake_kite):
    """Old: the sheet's price and ATR came from yfinance (30 days, .NS then .BO then bare)."""
    price, atr = recommendation_service._fetch_live_price_atr("RELIANCE")
    assert price == 130 and atr > 0
    fake_kite["logged_in"] = False
    data_fetcher._candle_path("TCS").unlink(missing_ok=True)
    sheet = recommendation_service.generate_recommendation("TCS", "BUY", 0.5)
    assert sheet["error"].startswith("No price: Kite's day bars could not be read")


def _imports(path: Path) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            names.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module.split(".")[0])
    return names


def test_no_website_price_api_and_yfinance_only_for_fundamentals():
    """The broker asks no NSE / BSE website API, Stooq or Yahoo for a price or a candle; yfinance is imported only by
    the fundamentals read of the holding analysis (Kite serves no fundamentals: T-3745 hand-back)."""
    retired = ("nseindia.com/api/", "nseindia.com/get-quotes", "api.bseindia.com", "stooq.com", "yf.Search",
               "yfinance.Search")
    offenders, yf_importers = [], []
    for path in sorted(SRC.rglob("*.py")):
        text = path.read_text(encoding="utf-8")
        offenders += [f"{path.relative_to(SRC)}: {needle}" for needle in retired if needle in text]
        if "yfinance" in _imports(path):
            yf_importers.append(str(path.relative_to(SRC)).replace("\\", "/"))
    assert offenders == []
    assert yf_importers == ["services/holding_analysis_service.py"]

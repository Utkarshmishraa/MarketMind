"""T-933 (FT-35): an unknown symbol lookup is bounded in provider calls, not wall-clock.

Every provider is isolated (Kite instrument dump and historical via insight_data_client, yfinance, the Stooq/NSE/BSE
HTTP fetches); no network is touched. Root cause measured on the old code: the first lookup of an unknown symbol made
2 instrument-dump downloads, 3 Yahoo probes and a Stooq fetch inside ``fetch_candles`` (which then writes the 7-day
no-data marker), and ``analyze_ticker`` then re-probed yfinance directly for every exchange pass (X.NS, then X.BO and
X.NS again) without consulting that marker: 6 extra yfinance calls on the first lookup and 3 on every later lookup
once the 5-minute in-memory cache expired. Each yfinance probe of an unknown ticker is a round trip of ~1 s.
"""

from __future__ import annotations

import contextlib
import sqlite3
import sys
import urllib.error
import urllib.request
from collections import Counter
from pathlib import Path

import pandas as pd
import pytest

AI_APP_ROOT = Path(__file__).resolve().parents[1]
for candidate in (AI_APP_ROOT,):
    if str(candidate) not in sys.path:
        sys.path.insert(0, str(candidate))

import yfinance  # noqa: E402

from src.services import broker_positions, data_fetcher, insight_data_client, market_data_service  # noqa: E402
import src.services.ticker_intelligence_service as tis  # noqa: E402


class _EmptyTicker:
    def __init__(self, calls: Counter, symbol: str):
        self._calls = calls
        self._symbol = symbol

    def history(self, *args, **kwargs):
        self._calls[f"yfinance:{self._symbol}"] += 1
        return pd.DataFrame(columns=["Open", "High", "Low", "Close", "Volume"])


@pytest.fixture
def isolated_providers(monkeypatch, tmp_path):
    calls: Counter = Counter()

    def _db():
        db = sqlite3.connect(":memory:")
        db.execute("CREATE TABLE ticker_universe (symbol TEXT, last_snapshot TEXT, last_analyzed_at TEXT, exchange TEXT)")
        return contextlib.closing(db)

    monkeypatch.setattr(tis, "_db_initialized", True)
    monkeypatch.setattr(tis, "connect_db", lambda _path, timeout=5: _db())
    monkeypatch.setattr(tis, "_db_path", lambda: ":memory:")

    monkeypatch.setattr(data_fetcher, "_CANDLE_DIR", tmp_path)
    monkeypatch.setattr(data_fetcher, "_has_kite_credentials", lambda: True)

    def _instruments(exchange, client=None):
        calls[f"instruments:{exchange}"] += 1
        return [{"tradingsymbol": "RELIANCE", "instrument_type": "EQ", "instrument_token": 738561}]

    def _historical(*args, **kwargs):
        calls["kite:historical"] += 1
        return []

    def _urlopen(req, *args, **kwargs):
        url = req.full_url if hasattr(req, "full_url") else str(req)
        calls[f"http:{url.split('/')[2]}"] += 1
        raise urllib.error.URLError("isolated test: no network")

    monkeypatch.setattr(broker_positions, "_fetch_catalogue", _instruments)   # T-963: the one per-day reader
    monkeypatch.setattr(insight_data_client, "historical", _historical)
    monkeypatch.setattr(urllib.request, "urlopen", _urlopen)
    monkeypatch.setattr(yfinance, "Ticker", lambda symbol, *a, **k: _EmptyTicker(calls, symbol))
    monkeypatch.setattr(market_data_service, "_CACHE", _empty_cache())
    return calls


def test_first_unknown_lookup_probes_each_provider_once(isolated_providers):
    calls = isolated_providers

    result = tis.scan_single_ticker("NOSUCHSYM")

    assert result.get("error") == "insufficient_data"
    assert result["attemptedExchanges"] == ["NSE", "BSE"]
    # One dump per exchange, one Yahoo probe per candidate suffix, one Stooq fetch; no duplicate yfinance probe.
    assert calls == Counter({
        "instruments:NSE": 1,
        "instruments:BSE": 1,
        "yfinance:NOSUCHSYM.NS": 1,
        "yfinance:NOSUCHSYM.BO": 1,
        "yfinance:NOSUCHSYM": 1,
        "http:stooq.com": 1,
    })


def test_repeat_unknown_lookup_after_memory_cache_expiry_makes_no_provider_call(isolated_providers, monkeypatch):
    calls = isolated_providers
    tis.scan_single_ticker("NOSUCHSYM")
    calls.clear()
    monkeypatch.setattr(market_data_service, "_CACHE", _empty_cache())  # the 5-minute in-memory cache has expired

    result = tis.scan_single_ticker("NOSUCHSYM")

    assert result.get("error") == "insufficient_data"
    assert sum(calls.values()) == 0, calls


def test_instrument_dump_is_downloaded_once_for_several_unknown_symbols(isolated_providers):
    calls = isolated_providers

    for symbol in ("NOSUCHA", "NOSUCHB", "NOSUCHC"):
        tis.scan_single_ticker(symbol)

    assert calls["instruments:NSE"] == 1
    assert calls["instruments:BSE"] == 1


def test_short_history_still_falls_back_to_yfinance(isolated_providers, monkeypatch):
    """The direct yfinance fallback stays for a symbol that is not known-missing (short cached history)."""
    calls = isolated_providers
    monkeypatch.setattr(data_fetcher, "fetch_candles", lambda _symbol: [])

    market_data_service.analyze_ticker("SHORTHIST", exchange="NSE")

    assert calls["yfinance:SHORTHIST.NS"] == 1


def _empty_cache():
    """T-2996: the analysis cache is a bounded cache (keys + age), not a dict."""
    from src.core.bounded_cache import BoundedCache
    return BoundedCache(market_data_service._CACHE_MAX_KEYS, market_data_service._CACHE_MAX_AGE_S)

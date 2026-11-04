"""R11-23 (T-2718): the recommendation sheet and the holding analysis say their failed reads in the log (error type
only) instead of a silent pass; the outcome stays the same (no measured statistics = None, no live price = the candle)."""

from __future__ import annotations

import logging
import sys
import types

import pytest

from src.services import holding_analysis_service as has
from src.services import live_prices_service
from src.services import recommendation_service as rec


class _Boom(RuntimeError):
    pass


class _Stop(Exception):
    pass


def _boom(*_args, **_kwargs):
    raise _Boom("raw body secret")


def test_strategy_statistics_read_failure_is_logged_and_stays_none(monkeypatch, caplog):
    monkeypatch.setattr(rec, "ensure_wealth_schema", lambda: None)
    monkeypatch.setattr(rec, "connect_db", _boom)
    caplog.set_level(logging.WARNING, logger=rec.__name__)
    assert rec._get_strategy_perf("breakout") is None
    assert "recommendation: strategy statistics read failed: _Boom" in caplog.text
    assert "secret" not in caplog.text


def test_live_price_read_failure_is_logged_and_reads_zero(monkeypatch, caplog):
    monkeypatch.setitem(sys.modules, "yfinance", types.SimpleNamespace(Ticker=_boom))
    caplog.set_level(logging.WARNING, logger=rec.__name__)
    assert rec._fetch_live_price_atr("TCS") == (0.0, 0.0)
    assert "recommendation: live price / ATR read failed: _Boom" in caplog.text


def test_holding_analysis_live_price_failure_is_logged(monkeypatch, caplog):
    bars = [{"date": f"2026-{1 + i // 28:02d}-{1 + i % 28:02d}", "open": 100 + i, "high": 102 + i, "low": 99 + i,
             "close": 101 + i, "volume": 1000} for i in range(60)]
    monkeypatch.setattr(has, "_load_candles", lambda *_a, **_k: bars)
    monkeypatch.setattr(live_prices_service, "get_live_prices", _boom)

    def stop(*_a, **_k):   # the step after the live price: end the run here, the warning is already written
        raise _Stop

    monkeypatch.setattr(has, "_load_position", stop)
    caplog.set_level(logging.WARNING, logger=has.__name__)
    with pytest.raises(_Stop):
        has.get_holding_analysis("TCS")
    assert "holding analysis: live price read failed: _Boom" in caplog.text
    assert "secret" not in caplog.text

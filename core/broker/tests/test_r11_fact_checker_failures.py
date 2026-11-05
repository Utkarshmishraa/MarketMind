"""R11-19 (T-2714): the fact checker's failed reads are said in the log (error type only), never swallowed, and a
ratio the source does not send stays None ("not available"), never a made-up 0 %."""

from __future__ import annotations

import logging
import sys
import types

from src.services import fact_checker


class _Boom(RuntimeError):
    pass


def _fake_yf(info):
    ticker = types.SimpleNamespace(fast_info={}, info=info)
    return types.SimpleNamespace(Ticker=lambda _ts: ticker)


def test_summary_read_failure_logs_a_warning_and_still_fetches(monkeypatch, caplog):
    def broken_connect():
        raise _Boom("db path /secret/value")
    monkeypatch.setattr(fact_checker, "ensure_wealth_schema", lambda: None)
    monkeypatch.setattr(fact_checker, "connect_db", broken_connect)
    monkeypatch.setattr(fact_checker, "_fetch_fundamentals_yf", lambda symbol: {"pe_ratio": 20.0})
    caplog.set_level(logging.WARNING, logger=fact_checker.__name__)
    assert fact_checker._get_fundamentals("TCS") == {"pe_ratio": 20.0}
    assert "fact_checker stock summary read failed: _Boom" in caplog.text
    assert "secret" not in caplog.text


def test_fundamentals_read_failure_logs_and_returns_empty(monkeypatch, caplog):
    def explode(_ts):
        raise _Boom("raw body with token=abc")
    monkeypatch.setitem(sys.modules, "yfinance", types.SimpleNamespace(Ticker=explode))
    caplog.set_level(logging.WARNING, logger=fact_checker.__name__)
    assert fact_checker._fetch_fundamentals_yf("TCS") == {}
    assert "fact_checker fundamentals read failed: _Boom" in caplog.text
    assert "token" not in caplog.text


def test_a_missing_ratio_stays_none_not_zero(monkeypatch):
    monkeypatch.setitem(sys.modules, "yfinance", _fake_yf({"trailingPE": 25.0, "revenueGrowth": 0.12}))
    got = fact_checker._fetch_fundamentals_yf("TCS")
    assert got["revenue_growth_pct"] == 12.0
    assert got["roe_pct"] is None and got["profit_growth_pct"] is None and got["debt_to_equity"] is None
    monkeypatch.setattr(fact_checker, "_get_fundamentals", lambda symbol: got)
    check = fact_checker.verify("TCS", "ROE of 0% and profit growth of 0%")
    assert [c["ok"] for c in check["checks"]] == [None, None]
    assert check["verified"] is True and check["issues"] == []

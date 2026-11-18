"""T-3023: backtest files read ideas facts through their owners or shared, never ideas in-process or by store name.

regime.py takes the one shared Wilder ATR, the CLI's run metadata asks the engine for its equity label horizons, the
cost-share study reads the shared round-trip cost, and alert_check's live-store guard reads the store's places from
ideas.config. Each test fails on the code before the move."""
from __future__ import annotations

import ast
from datetime import date, timedelta
from pathlib import Path

import pytest

CORE = Path(__file__).resolve().parents[2]


def _imports(rel: str) -> set[str]:
    tree = ast.parse((CORE / rel).read_text(encoding="utf-8"))
    out: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            out |= {a.name for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            out.add(node.module)
    return out


@pytest.mark.parametrize("rel", ["backtest/selection/regime.py", "backtest/core/cli.py",
                                 "backtest/tools/strategy_research_study.py"])
def test_no_ideas_import(rel):
    assert not {m for m in _imports(rel) if m == "ideas" or m.startswith("ideas.")}


def _bars(n: int):
    from shared.contracts.bar import Bar
    from shared.session import IST
    from datetime import datetime
    out, price = [], 100.0
    for i in range(n):
        day = date(2026, 1, 1) + timedelta(days=i)
        price += (1.5 if i % 7 < 4 else -1.1)
        out.append(Bar(datetime(day.year, day.month, day.day, 9, 15, tzinfo=IST), price - 0.5, price + 1.2 + (i % 3) * 0.4,
                       price - 1.3, price, 1000 + i))
    return out


def test_regime_atr_is_the_shared_atr():
    from backtest.selection import regime
    from shared.contracts.indicators import atr
    bars = _bars(120)
    hlc = [b.high for b in bars], [b.low for b in bars], [b.close for b in bars]
    assert regime.atr(*regime._hlc(bars), 14) == atr(*hlc, 14)
    ratios = [a / b.close for a, b in zip(atr(*hlc, 10), bars) if a is not None and b.close > 0][-60:]
    from bisect import bisect_left
    window = sorted(ratios)
    assert regime.atr_percentile(bars, 60, 10) == bisect_left(window, ratios[-1]) / max(len(window) - 1, 1)


def test_engine_equity_horizon_sessions_is_the_live_time_limit():
    from backtest.core import engine
    from ideas.ideas.lifecycle import time_limit_sessions
    from shared.contracts.ideas_params import load_params
    params = load_params()
    assert engine.equity_horizon_sessions(params) == {h: time_limit_sessions(h, params)
                                                      for h in ("FLASH", "SHORT_TERM", "INTRADAY")}


def test_alert_check_guards_both_store_places(monkeypatch, tmp_path):
    from backtest import alert_check
    from ideas.config import DEFAULT_TRADING_DB
    assert "orchestrator.sqlite3" not in (CORE / "backtest/alert_check.py").read_text(encoding="utf-8")
    monkeypatch.delenv("ORCHESTRATOR_DB_PATH", raising=False)
    assert alert_check._forbidden_paths() == {DEFAULT_TRADING_DB.resolve()}
    live = tmp_path / "live.sqlite3"
    monkeypatch.setenv("ORCHESTRATOR_DB_PATH", str(live))
    assert alert_check._forbidden_paths() == {DEFAULT_TRADING_DB.resolve(), live.resolve()}
    with pytest.raises(SystemExit):
        alert_check._fresh_db(live)

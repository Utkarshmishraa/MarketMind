"""D-008: no hard-coded win rates, no Kelly sizing, no 'confidence' passed through as a probability."""
from __future__ import annotations

import inspect
import sys
from pathlib import Path

AI_APP_ROOT = Path(__file__).resolve().parents[1]
if str(AI_APP_ROOT) not in sys.path:
    sys.path.insert(0, str(AI_APP_ROOT))

from src.services import recommendation_service as rs  # noqa: E402


def test_no_default_win_rates_or_kelly_in_source():
    src = inspect.getsource(rs)
    for banned in ("_DEFAULT_PERF", "kelly", "0.55", "half_kelly", "win_rate\":  "):
        assert banned not in src.replace("win_rate\", \"avg", "")  # table column names are fine


def test_no_strategy_row_means_null_stats_and_no_data_basis(monkeypatch):
    monkeypatch.setattr(rs, "_get_strategy_perf", lambda s: None)
    rec = rs.generate_recommendation("SBIN", "BREAKOUT", 0.9, current_price=100.0, atr=2.0)
    assert rec["strategyStats"] is None
    assert rec["basis"] == "NO_DATA"
    assert "winRate" not in rec and "kellyFraction" not in rec and "confidence" not in rec
    assert rec["alertScoreStatus"] == "UNCALIBRATED_NOT_A_PROBABILITY"


def test_measured_row_is_labelled_and_never_sizes(monkeypatch):
    monkeypatch.setattr(rs, "_get_strategy_perf", lambda s: {"win_rate": 0.4, "avg_win_loss": 1.5})
    a = rs.generate_recommendation("SBIN", "BUY", 0.95, current_price=100.0, atr=2.0)
    b = rs.generate_recommendation("SBIN", "BUY", 0.20, current_price=100.0, atr=2.0)
    assert a["strategyStats"]["evidenceStatus"] == "IN_SAMPLE_BACKTEST_UNVALIDATED"
    assert a["strategyStats"]["winRate"] == 0.4
    # T-1177: no size at all; the levels do not depend on the alert score or the win rate
    for rec in (a, b):
        assert "positionSize" not in rec and "positionValue" not in rec
        assert "Desk" in rec["sizingBasis"] and "ideas service" in rec["sizingBasis"]
    assert (a["stopLoss"], a["takeProfit"]) == (b["stopLoss"], b["takeProfit"])
    # independent expectation: 2 x ATR stop and 4 x ATR target around the entry
    assert (a["stopLoss"], a["takeProfit"]) == (96.0, 108.0)


def test_sell_levels_mirror_the_buy_levels(monkeypatch):
    monkeypatch.setattr(rs, "_get_strategy_perf", lambda s: None)
    rec = rs.generate_recommendation("SBIN", "BREAKDOWN", 0.5, current_price=100.0, atr=2.0)
    assert rec["direction"] == "SELL" and (rec["stopLoss"], rec["takeProfit"]) == (104.0, 92.0)

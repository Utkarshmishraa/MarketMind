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


def test_the_sheet_carries_levels_and_no_strategy_statistics():
    # T-3615: the strategy_performance table had no writer, so its statistics are deleted, not shown as NO_DATA
    rec = rs.generate_recommendation("SBIN", "BREAKOUT", 0.9, current_price=100.0, atr=2.0)
    assert "strategyStats" not in rec and "basis" not in rec
    assert "winRate" not in rec and "kellyFraction" not in rec and "confidence" not in rec
    assert rec["alertScoreStatus"] == "UNCALIBRATED_NOT_A_PROBABILITY"


def test_the_sheet_never_sizes():
    a = rs.generate_recommendation("SBIN", "BUY", 0.95, current_price=100.0, atr=2.0)
    b = rs.generate_recommendation("SBIN", "BUY", 0.20, current_price=100.0, atr=2.0)
    # T-1177: no size at all; the levels do not depend on the alert score
    for rec in (a, b):
        assert "positionSize" not in rec and "positionValue" not in rec
        assert "Ideas" in rec["sizingBasis"] and "ideas service" in rec["sizingBasis"]
    assert (a["stopLoss"], a["takeProfit"]) == (b["stopLoss"], b["takeProfit"])
    # independent expectation: 2 x ATR stop and 4 x ATR target around the entry
    assert (a["stopLoss"], a["takeProfit"]) == (96.0, 108.0)


def test_sell_levels_mirror_the_buy_levels():
    rec = rs.generate_recommendation("SBIN", "BREAKDOWN", 0.5, current_price=100.0, atr=2.0)
    assert rec["direction"] == "SELL" and (rec["stopLoss"], rec["takeProfit"]) == (104.0, 92.0)

from dataclasses import replace
from datetime import datetime, timezone

import pytest

from orchestrator.contracts import RiskDecision
from orchestrator.risk import RiskContext, RiskEngine


def context():
    return RiskContext(
        instrument="NIFTY", direction="CE", regime="TRENDING_BULLISH",
        regime_confidence="STRONG", direction_strength="STRONG",
        data_confidence="HIGH", provider_agreement=True,
        bid_ask_spread_pct=1, option_volume=1000, option_oi=1000,
        premium=100, entry_trigger_level=25000, current_price=25000,
        vwap=24900, atr=50, is_opening_period=False, is_expiry_day=False,
        minutes_to_close=180, now=datetime(2026, 10, 2, 6, tzinfo=timezone.utc))


@pytest.mark.parametrize("field,code", [
    ("premium", "OPTION_PREMIUM_UNAVAILABLE"),
    ("bid_ask_spread_pct", "OPTION_SPREAD_UNAVAILABLE"),
    ("option_volume", "OPTION_VOLUME_UNAVAILABLE"),
    ("option_oi", "OPTION_OI_UNAVAILABLE"),
    ("entry_trigger_level", "ENTRY_TRIGGER_UNAVAILABLE"),
])
@pytest.mark.parametrize("value", [None, float("nan"), float("inf"), -1, True])
def test_invalid_mandatory_evidence_blocks_entry(field, code, value):
    result = RiskEngine().evaluate(replace(context(), **{field: value}))
    assert result.decision is RiskDecision.BLOCKED
    assert code in result.blocks


def test_absent_session_blocks_entry():
    result = RiskEngine().evaluate(replace(context(), minutes_to_close=None))
    assert "MARKET_SESSION_UNAVAILABLE" in result.blocks


def test_complete_evidence_passes_existing_gate():
    # T-220: a complete index entry also needs the option plan (stop/T1), Kite lot size and the day's rupee loss.
    from orchestrator.tests.test_t220_index_risk import engine, plan
    assert engine().evaluate(plan()).decision is RiskDecision.ALLOWED
    assert "OPTION_STOP_UNAVAILABLE" in clean_day(RiskEngine()).evaluate(context()).blocks


def clean_day(engine):
    """The engine fails closed until it has the Tracker's day state; give it a clean trading day."""
    engine.sync_daily_state({"trade_date": engine._stats.date, "trades_taken": 0, "consecutive_losses": 0,
                             "daily_loss_premium_points": 0.0})
    return engine

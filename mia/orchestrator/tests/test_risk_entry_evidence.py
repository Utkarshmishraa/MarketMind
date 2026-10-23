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


# ── T-345: Insight volume/OI are units; the limits are lots ──────────────────────────────────────────────────
def _lots_blocks(units_v, units_oi, lot):
    from orchestrator.pipeline import units_to_lots
    ctx = replace(context(), option_volume=units_to_lots(units_v, lot), option_oi=units_to_lots(units_oi, lot))
    return RiskEngine().evaluate(ctx).blocks


def test_units_to_lots_conversion_lot_65():
    from orchestrator.pipeline import units_to_lots
    assert units_to_lots(6500, 65) == 100.0 and units_to_lots(3250, 65) == 50.0
    for bad in (None, True, "x", float("nan")):
        assert units_to_lots(bad, 65) is None or bad != bad
    for lot in (None, 0, -65, True, "65"):
        assert units_to_lots(6500, lot) is None


def test_100_lots_in_units_passes_the_100_lot_minimum_and_50_lots_fails():
    ok = _lots_blocks(6500, 16250, 65)       # 100 lots volume, 250 lots OI: exactly the minimums (OI 250, owner 24 Oct)
    assert "INSUFFICIENT_OPTION_VOLUME" not in ok and "INSUFFICIENT_OPTION_OI" not in ok
    low = _lots_blocks(3250, 8125, 65)       # 50 lots, 125 lots
    assert "INSUFFICIENT_OPTION_VOLUME" in low and "INSUFFICIENT_OPTION_OI" in low


def test_missing_lot_size_makes_volume_and_oi_unavailable():
    blocks = _lots_blocks(6500, 32500, None)
    assert "OPTION_VOLUME_UNAVAILABLE" in blocks and "OPTION_OI_UNAVAILABLE" in blocks


def test_risk_yaml_lot_limits_unchanged_and_nifty_weekly_is_disabled_by_default():
    from orchestrator.ideas.risk_gate import load_config
    cfg, _ = load_config()
    oq = cfg["option_quality"]
    assert oq["min_option_volume"] == 100 and oq["min_option_oi"] == 250
    assert oq["nifty_weekly"] == {"enabled": False, "min_volume_lots": 1000, "min_oi_lots": 5000, "max_spread_pct": 1.0}

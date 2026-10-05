"""T-020 part 2: account-wide daily risk state from the Trade Tracker (SIMULATED trades)."""
from datetime import datetime, timedelta, timezone

from orchestrator.risk import RiskContext, RiskEngine
from trade_tracker.lifecycle import PriceObservation, TrackedSetup
from trade_tracker.storage import TradeRepository

IST = timezone(timedelta(hours=5, minutes=30))


def _setup(trade_id, now, lot=65):
    return TrackedSetup(trade_id=trade_id, forecast_id=f"f-{trade_id}", decision_id=f"d-{trade_id}",
                        underlying="NIFTY", provider_symbol=f"sym-{trade_id}", instrument_token=f"tok-{trade_id}",
                        option_type="CE", expiry=now + timedelta(days=1), triggered_at=now - timedelta(minutes=5),
                        entry=100, stop=80, target_1=120, target_2=140, underlying_invalidation=20000,
                        lot_size=lot, mode="PAPER")


def _quote(trade_id, at, premium):
    return PriceObservation(event_id=f"q-{trade_id}-{premium}", observed_at=at, instrument_token=f"tok-{trade_id}",
                            provider_symbol=f"sym-{trade_id}", underlying="NIFTY", premium=premium, spot=22400,
                            quality="VALID", mode="SIMULATED")


def test_tracker_day_state_counts_trades_losses_and_last_stop(tmp_path):
    repo = TradeRepository(tmp_path / "tracker.db")
    repo.initialize()
    now = datetime.now(timezone.utc)
    for tid in ("a", "b", "c"):
        repo.accept_setup(_setup(tid, now))
    repo.observe("a", _quote("a", now - timedelta(minutes=3), 140), now - timedelta(minutes=3))  # target 2: +40
    repo.observe("b", _quote("b", now - timedelta(minutes=2), 79), now - timedelta(minutes=2))   # stop: -21
    repo.observe("c", _quote("c", now - timedelta(minutes=1), 75), now - timedelta(minutes=1))   # stop: -25
    state = TradeRepository(tmp_path / "tracker.db").risk_day((now - timedelta(minutes=5)).astimezone(IST).date().isoformat())
    assert state["trades_taken"] == 3 and state["trades_closed"] == 3
    assert state["consecutive_losses"] == 2
    assert state["net_premium_points"] == -6.0 and state["daily_loss_premium_points"] == 6.0
    assert state["daily_loss_rupees"] == 390.0
    assert datetime.fromisoformat(state["last_stop_at"]) == (now - timedelta(minutes=1)).astimezone(IST)
    assert repo.risk_day("2000-01-01")["trades_taken"] == 0


def _ctx():
    return RiskContext(instrument="NIFTY", direction="CE_BIAS", regime="TRENDING_UP", regime_confidence="STRONG",
                       direction_strength="STRONG", data_confidence="HIGH", provider_agreement=True,
                       bid_ask_spread_pct=0.5, option_volume=1000, option_oi=5000, premium=100.0,
                       entry_trigger_level=22400.0, current_price=22400.0, vwap=22390.0, atr=40.0,
                       is_opening_period=False, is_expiry_day=False, minutes_to_close=200.0)


def test_risk_engine_fails_closed_without_tracker_state_and_applies_it_when_present():
    engine = RiskEngine()
    today = engine._today()
    engine.sync_daily_state(None)
    assert "DAILY_RISK_STATE_UNAVAILABLE" in engine.evaluate(_ctx()).blocks
    engine.sync_daily_state({"trade_date": "2000-01-01", "trades_taken": 0, "consecutive_losses": 0,
                             "daily_loss_premium_points": 0})
    assert "DAILY_RISK_STATE_UNAVAILABLE" in engine.evaluate(_ctx()).blocks   # stale day is not today's state
    stop = datetime.now(timezone.utc) - timedelta(minutes=5)
    engine.sync_daily_state({"trade_date": today, "trades_taken": 5, "consecutive_losses": 2,   # limit is 5 (user decision 5 Oct night)
                             "daily_loss_premium_points": 6.0, "last_stop_at": stop.isoformat(), "last_trade_at": None})
    blocks = engine.evaluate(_ctx()).blocks
    assert "DAILY_RISK_STATE_UNAVAILABLE" not in blocks
    assert {"MAX_TRADES_PER_DAY_REACHED", "MAX_CONSECUTIVE_LOSSES_REACHED", "COOLDOWN_ACTIVE"} <= set(blocks)


def test_pipeline_helpers_take_kite_facts_and_ignore_labels():
    from datetime import date

    from orchestrator.pipeline import _iso_date, _positive
    assert _iso_date("2026-10-06") == date(2026, 10, 6)
    assert _iso_date("CURRENT") is None and _iso_date(None) is None      # remote label is not an expiry
    assert _positive(50.0) == 50.0 and _positive(0) is None and _positive(True) is None and _positive("50") is None


def test_codex_findings_invalid_day_state_fails_closed():
    """Codex review of T-020: negative, non-finite, bool or naive-time values never become today's state."""
    engine = RiskEngine()
    today = engine._today()
    good = {"trade_date": today, "trades_taken": 0, "consecutive_losses": 0, "daily_loss_premium_points": 0.0,
            "last_stop_at": None, "last_trade_at": None}
    engine.sync_daily_state(good)
    assert "DAILY_RISK_STATE_UNAVAILABLE" not in engine.evaluate(_ctx()).blocks
    for bad in ({"trades_taken": -1}, {"consecutive_losses": 1.5}, {"trades_taken": True},
                {"daily_loss_premium_points": float("nan")}, {"daily_loss_premium_points": -3},
                {"last_stop_at": "2026-10-05T10:00:00"}):
        engine.sync_daily_state({**good, **bad})
        assert "DAILY_RISK_STATE_UNAVAILABLE" in engine.evaluate(_ctx()).blocks, bad


def test_unknown_pnl_close_never_resets_the_loss_streak(tmp_path):
    repo = TradeRepository(tmp_path / "tracker.db")
    repo.initialize()
    now = datetime.now(timezone.utc)
    for tid in ("a", "b"):
        repo.accept_setup(_setup(tid, now))
    repo.observe("a", _quote("a", now - timedelta(minutes=3), 79), now - timedelta(minutes=3))      # stop
    repo.monitoring_state("b", "EXPIRED", now - timedelta(minutes=1), "SIMULATED expiry")          # no price
    day = (now - timedelta(minutes=5)).astimezone(IST).date().isoformat()
    state = repo.risk_day(day)
    assert state["trades_closed"] == 2 and state["closes_with_unknown_pnl"] == 1
    assert state["consecutive_losses"] == 2          # the price-less expiry does not reset the streak


def test_daily_loss_limit_is_2500_rupees():
    """T-152 (user, 5 Oct): max daily loss Rs 2,500 across the day's tracked trades."""
    engine = RiskEngine()
    assert engine._config["trading"]["max_daily_loss_rupees"] == 2500
    base = {"trade_date": engine._today(), "trades_taken": 1, "consecutive_losses": 1,
            "daily_loss_premium_points": 20.0, "last_stop_at": None, "last_trade_at": None}
    engine.sync_daily_state({**base, "daily_loss_rupees": 2499.0})
    assert "MAX_DAILY_LOSS_REACHED" not in engine.evaluate(_ctx()).blocks
    engine.sync_daily_state({**base, "daily_loss_rupees": 2500.0})
    result = engine.evaluate(_ctx())
    assert "MAX_DAILY_LOSS_REACHED" in result.blocks and any("2,500" in r for r in result.reasons)


def test_non_object_tracker_payload_fails_closed():
    """Codex re-review of T-020: list/string/number JSON must not crash the analysis."""
    engine = RiskEngine()
    for payload in ([], "x", 3, None):
        engine.sync_daily_state(payload)
        assert "DAILY_RISK_STATE_UNAVAILABLE" in engine.evaluate(_ctx()).blocks

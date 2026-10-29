"""T-020 part 2: account-wide daily risk state from the Trade Tracker (SIMULATED trades)."""
from datetime import datetime, timedelta, timezone

from orchestrator.ideas.risk_gate import DayRiskMeter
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
                       is_expiry_day=False, minutes_to_close=200.0)


PERSONAL = {"DAILY_RISK_STATE_UNAVAILABLE", "MAX_TRADES_PER_DAY_REACHED", "MAX_CONSECUTIVE_LOSSES_REACHED", "COOLDOWN_ACTIVE", "MAX_DAILY_LOSS_REACHED", "DAILY_LOSS_LIMIT_UNCONFIGURED"}


def test_tracker_day_state_feeds_the_advisory_meter_only_never_a_block():
    """T-362 / D-006 (replaces the T-020 fail-closed block): the Tracker day state is read for the ADVISORY meter;
    unknown, stale or terrible day states never add a block."""
    engine, meter = RiskEngine(), DayRiskMeter()
    today = meter._today()
    meter.sync_daily_state(None)
    assert not PERSONAL & set(engine.evaluate(_ctx()).blocks) and meter.risk_today()["available"] is False
    meter.sync_daily_state({"trade_date": "2000-01-01", "trades_taken": 0, "consecutive_losses": 0,
                             "daily_loss_premium_points": 0})
    assert meter.risk_today()["available"] is False      # a stale day is not today's state
    stop = datetime.now(timezone.utc) - timedelta(minutes=5)
    meter.sync_daily_state({"trade_date": today, "trades_taken": 50, "consecutive_losses": 9,
                             "daily_loss_premium_points": 600.0, "daily_loss_rupees": 39000.0,
                             "last_stop_at": stop.isoformat(), "last_trade_at": None})
    assert not PERSONAL & set(engine.evaluate(_ctx()).blocks)
    block = meter.risk_today()
    assert block["available"] is True and block["trades_taken"] == 50 and block["enforcement"] == "ADVISORY"


def test_pipeline_helpers_take_kite_facts_and_ignore_labels():
    from datetime import date

    from orchestrator.pipeline import _iso_date, _positive
    assert _iso_date("2026-10-06") == date(2026, 10, 6)
    assert _iso_date("CURRENT") is None and _iso_date(None) is None      # remote label is not an expiry
    assert _positive(50.0) == 50.0 and _positive(0) is None and _positive(True) is None and _positive("50") is None


def test_codex_findings_invalid_day_state_is_never_shown_as_fact():
    """Codex review of T-020: negative, non-finite, bool or naive-time values never become today's state (the ADVISORY
    meter reads unavailable); since T-362 they also never block an entry."""
    engine, meter = RiskEngine(), DayRiskMeter()
    today = meter._today()
    good = {"trade_date": today, "trades_taken": 0, "consecutive_losses": 0, "daily_loss_premium_points": 0.0,
            "last_stop_at": None, "last_trade_at": None}
    meter.sync_daily_state(good)
    assert meter.risk_today()["available"] is True
    for bad in ({"trades_taken": -1}, {"consecutive_losses": 1.5}, {"trades_taken": True},
                {"daily_loss_premium_points": float("nan")}, {"daily_loss_premium_points": -3},
                {"last_stop_at": "2026-10-05T10:00:00"}):
        meter.sync_daily_state({**good, **bad})
        assert meter.risk_today()["available"] is False, bad
        assert not PERSONAL & set(engine.evaluate(_ctx()).blocks), bad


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


def test_no_daily_loss_limit_is_a_gate_any_more():
    """T-152 limit removed as a gate by D-006 (6 Oct): risk.yaml has no trading block; a Rs 25,000 day still allows."""
    engine, meter = RiskEngine(), DayRiskMeter()
    assert "trading" not in engine._config
    meter.sync_daily_state({"trade_date": meter._today(), "trades_taken": 1, "consecutive_losses": 1,
                             "daily_loss_premium_points": 20.0, "daily_loss_rupees": 25000.0,
                             "last_stop_at": None, "last_trade_at": None})
    assert not PERSONAL & set(engine.evaluate(_ctx()).blocks)


def test_non_object_tracker_payload_fails_closed():
    """Codex re-review of T-020: list/string/number JSON must not crash the analysis (meter reads unavailable)."""
    engine, meter = RiskEngine(), DayRiskMeter()
    for payload in ([], "x", 3, None):
        meter.sync_daily_state(payload)
        assert meter.risk_today()["available"] is False and not PERSONAL & set(engine.evaluate(_ctx()).blocks)

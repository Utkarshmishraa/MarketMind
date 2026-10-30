"""T-020 part 2: account-wide daily risk state from the Trade Tracker (SIMULATED trades)."""
from datetime import datetime, timedelta, timezone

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


PERSONAL = {"DAILY_RISK_STATE_UNAVAILABLE", "MAX_TRADES_PER_DAY_REACHED", "MAX_CONSECUTIVE_LOSSES_REACHED", "COOLDOWN_ACTIVE", "MAX_DAILY_LOSS_REACHED", "DAILY_LOSS_LIMIT_UNCONFIGURED"}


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



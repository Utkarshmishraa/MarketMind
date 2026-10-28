from datetime import datetime, timedelta, timezone
import pytest
from trade_tracker.lifecycle import TrackedSetup, PriceObservation
from trade_tracker.storage import TradeRepository


def setup(now):
    return TrackedSetup(trade_id="trade1", forecast_id="forecast1", decision_id="decision1",
        underlying="NIFTY", provider_symbol="verified-contract", instrument_token="123",
        option_type="CE", expiry=now+timedelta(days=1), triggered_at=now-timedelta(minutes=1),
        entry=100, stop=80, target_1=120, target_2=140,
        underlying_invalidation=24900, lot_size=1, mode="PAPER")


@pytest.mark.parametrize("premium,spot,state", [(120,25000,"TARGET_1_HIT"),
    (140,25000,"TARGET_2_HIT"), (79,25000,"STOP_HIT"), (100,24899,"INVALIDATED")])
def test_persisted_lifecycle_and_duplicate_event(tmp_path, premium, spot, state):
    now = datetime.now(timezone.utc)
    path = tmp_path / "tracker.db"
    repo = TradeRepository(path)
    repo.initialize()
    repo.accept_setup(setup(now))
    restarted = TradeRepository(path)
    restarted.initialize()
    quote = PriceObservation(event_id="quote1", observed_at=now, instrument_token="123",
        provider_symbol="verified-contract", underlying="NIFTY", premium=premium,
        spot=spot, quality="VALID", mode="SIMULATED")
    result = restarted.observe("trade1", quote, now)
    assert result["event_type"] == state
    assert restarted.observe("trade1", quote, now) == result
    assert restarted.tracked_trades()[0]["state"] == state
    assert len(restarted.pending_notifications()) == 1
    restarted.mark_notification_accepted(result["event_id"])
    assert restarted.pending_notifications() == []


def test_contract_identity_and_original_setup_cannot_change(tmp_path):
    now = datetime.now(timezone.utc)
    repo = TradeRepository(tmp_path / "tracker.db")
    repo.initialize()
    original = setup(now)
    repo.accept_setup(original)
    with pytest.raises(ValueError, match="immutable"):
        repo.accept_setup(original.model_copy(update={"entry": 101}))
    quote = PriceObservation(event_id="q", observed_at=now, instrument_token="wrong",
        provider_symbol="verified-contract", underlying="NIFTY", premium=100,
        spot=25000, quality="VALID", mode="SIMULATED")
    with pytest.raises(ValueError, match="match"):
        repo.observe("trade1", quote, now)


def test_t2122_a_tracked_setup_can_no_longer_be_an_alert_mode_setup():
    """T-2122 (owner 28 Oct 2026): the SHADOW / PAPER / ALERT trading mode is deleted; the ALERT hand-off that once
    produced ALERT tracked setups is gone, so the contract refuses one and the Tracker has no ALERT branch."""
    from pydantic import ValidationError
    now = datetime.now(timezone.utc)
    with pytest.raises(ValidationError):
        TrackedSetup.model_validate({**setup(now).model_dump(), "mode": "ALERT"})

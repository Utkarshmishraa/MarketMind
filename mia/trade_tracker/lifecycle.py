"""Deterministic monitoring; shared contract classes re-exported for compatibility."""
from datetime import datetime
from market_contracts.trades import EquityIdea, TrackedSetup, PriceObservation


def equity_transition(setup: dict, state: str, price: float) -> str:
    """State machine for a cash-equity idea given a fresh spot price."""
    terminal = {"TARGET_HIT", "STOP_HIT", "CLOSED"}
    if state in terminal:
        return state
    side = setup["side"]
    stop = setup["stop"]
    target = setup["targets"][0] if setup.get("targets") else None
    if side == "BUY":
        if price <= stop:
            return "STOP_HIT"
        if target is not None and price >= target:
            return "TARGET_HIT"
    else:
        if price >= stop:
            return "STOP_HIT"
        if target is not None and price <= target:
            return "TARGET_HIT"
    return "ACTIVE"

def transition(setup: TrackedSetup, state: str, quote: PriceObservation, now: datetime):
    if quote.observed_at.tzinfo is None:
        raise ValueError("Quote timestamp requires timezone")
    if (quote.instrument_token != setup.instrument_token
            or quote.provider_symbol != setup.provider_symbol
            or quote.underlying != setup.underlying):
        raise ValueError("Quote does not match the tracked contract")
    if state in {"TARGET_2_HIT", "STOP_HIT", "INVALIDATED", "EXPIRED"}:
        return state
    age = (now - quote.observed_at).total_seconds()
    if now >= setup.expiry:
        return "EXPIRED"
    if (quote.quality != "VALID" or not 0 <= age <= 60
            or quote.observed_at < setup.triggered_at
            or (setup.mode == "ALERT" and quote.mode != "LIVE")):
        return "DATA_DEGRADED"
    if quote.premium <= setup.stop:
        return "STOP_HIT"
    if ((setup.option_type == "CE" and quote.spot <= setup.underlying_invalidation)
            or (setup.option_type == "PE" and quote.spot >= setup.underlying_invalidation)):
        return "INVALIDATED"
    if quote.premium >= setup.target_2:
        return "TARGET_2_HIT"
    if state == "TARGET_1_HIT" or quote.premium >= setup.target_1:
        return "TARGET_1_HIT"
    return "ACTIVE"

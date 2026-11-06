"""Deterministic monitoring; shared contract classes re-exported for compatibility."""
import os
from datetime import datetime
from shared.contracts.trades import TrackedSetup, PriceObservation


def quote_max_age_seconds() -> float:
    """Oldest quote the Tracker acts on (env `TRACKER_QUOTE_MAX_AGE_SECONDS`, default 60)."""
    try:
        value = float(os.getenv("TRACKER_QUOTE_MAX_AGE_SECONDS", "60").strip())
    except ValueError:
        return 60.0
    return value if value > 0 else 60.0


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
    if (quote.quality != "VALID" or not 0 <= age <= quote_max_age_seconds()
            or quote.observed_at < setup.triggered_at):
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

"""
Position Sizing — Phase 2.

Deterministic helpers for fixed-risk position sizing and ATR reference levels.
No network calls; pure math.
"""

from __future__ import annotations

import math


def calculate_position_size(
    account_value: float,
    entry_price: float,
    stop_loss: float,
    signal_confidence: float = 0.5,
    max_risk_fraction: float = 0.02,
) -> float:
    """
    Risk-based position size (number of shares).

    Risks `max_risk_fraction * account_value` on the trade.
    `signal_confidence` is retained for caller compatibility but ignored: an
    uncalibrated alert score is not a probability or a sizing input (D-008).
    Stop distance = entry_price - stop_loss (must be positive for a long).
    """
    stop_distance = entry_price - stop_loss
    if stop_distance <= 0 or entry_price <= 0:
        return 0.0
    risk_amount = account_value * max_risk_fraction
    return risk_amount / stop_distance


def calculate_risk_budget_position_size(
    account_value: float,
    entry_price: float,
    stop_loss: float,
    risk_fraction: float,
) -> int:
    """Return whole shares constrained by both loss budget and available capital."""
    stop_distance = entry_price - stop_loss
    if account_value <= 0 or entry_price <= 0 or stop_distance <= 0 or not 0 < risk_fraction <= 1:
        return 0
    risk_limited = math.floor(account_value * risk_fraction / stop_distance)
    capital_limited = math.floor(account_value / entry_price)
    return max(0, min(risk_limited, capital_limited))


def atr_stop_targets(
    entry_price: float,
    atr: float,
    direction: str = "BUY",
    stop_multiplier: float = 2.0,
    target_multiplier: float = 4.0,
) -> tuple[float, float]:
    """
    Returns (stop_loss, take_profit) based on ATR multiples.
    Default risk-reward is 1:2 (2×ATR stop, 4×ATR target).
    """
    if direction == "BUY":
        stop   = entry_price - stop_multiplier  * atr
        target = entry_price + target_multiplier * atr
    else:
        stop   = entry_price + stop_multiplier  * atr
        target = entry_price - target_multiplier * atr
    return round(stop, 2), round(target, 2)

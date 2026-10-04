"""
Position Sizing — Phase 2.

Deterministic helpers for Kelly Criterion and risk-based position sizing.
No network calls; pure math.
"""

from __future__ import annotations

import math


def kelly_fraction(win_rate: float, avg_win_loss_ratio: float) -> float:
    """
    Full Kelly fraction.  Caller should half-Kelly (multiply by 0.5) for real use.

    win_rate          : decimal probability of a winning trade (e.g. 0.55)
    avg_win_loss_ratio: avg_win / avg_loss (e.g. 2.0 means wins are twice losses)
    """
    if avg_win_loss_ratio <= 0:
        return 0.0
    k = (win_rate * avg_win_loss_ratio - (1 - win_rate)) / avg_win_loss_ratio
    return max(0.0, k)


def calculate_position_size(
    account_value: float,
    entry_price: float,
    stop_loss: float,
    signal_confidence: float = 0.5,
    max_risk_fraction: float = 0.02,
) -> float:
    """
    Risk-based position size (number of shares).

    Risks `max_risk_fraction * account_value * signal_confidence` on the trade.
    Stop distance = entry_price - stop_loss (must be positive for a long).
    """
    stop_distance = entry_price - stop_loss
    if stop_distance <= 0 or entry_price <= 0:
        return 0.0
    risk_amount = account_value * max_risk_fraction * max(0.1, min(1.0, signal_confidence))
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

"""ATR-to-premium levels of an option position: the stop is an ATR-multiple underlying move priced with the entry's
implied volatility (never closer than ``min_risk_pct``), the targets are R multiples of the premium risk (or, for inputs
stored without ``targets_r``, ATR-multiple moves priced the same way). Read by the personal rule levels
(ideas/ideas/levels.py). Settings: config/ideas.yaml ``option_levels``.
"""
from __future__ import annotations

from datetime import datetime

import market_rates
import shared.session
from shared.contracts.option_facts import bs_price, implied_vol
from ideas.ideas.options import OPTION_TICK_FALLBACK, round_premium
from shared.contracts.option_contract import Contract

LEVEL_INPUTS_VERSION = 2   # 2 = targets may be R multiples of the premium risk (option_levels.targets_r)


def index_min_sessions(params: dict) -> int:
    """The index-option expiry floor in NSE trading sessions (``option_levels.index_min_sessions_to_expiry``)."""
    return int(params["index_min_sessions_to_expiry"])


def expiry_floor(params: dict, index: bool) -> int:
    """The expiry floor in NSE trading sessions: index ``index_min_sessions`` or stock
    ``option_levels.stock_min_sessions_to_expiry``. A contract with fewer sessions left is outside these levels' horizon
    (personal levels switch to same-day premium levels there)."""
    return index_min_sessions(params) if index else int(params["stock_min_sessions_to_expiry"])


def level_inputs(entry: float, spot: float, contract: Contract, at: datetime, atr: float, params: dict) -> dict | None:
    """Every input ``atr_levels`` prices with, resolved at ``at`` (entry, spot, ATR, strike, the schedule's expiry instant
    and year fraction, the dated rate, the ATR multiples and the min-risk floor), so the levels are reproducible from the
    stored inputs alone (``levels_from_inputs``). None when the expiry has no schedule row."""
    try:
        expiry_at = contract.expiry_at()
    except shared.session.ScheduleError:
        return None
    rate = params.get("risk_free_rate")
    rate = float(rate) if isinstance(rate, (int, float)) and not isinstance(rate, bool) else market_rates.risk_free_rate()
    return {"version": LEVEL_INPUTS_VERSION, "entry": float(entry), "spot": float(spot), "atr": float(atr),
            "strike": float(contract.strike), "option_type": contract.option_type,
            "expiry": contract.expiry.isoformat(), "expiry_at": expiry_at.isoformat(), "at": at.isoformat(),
            "years": (expiry_at - at).total_seconds() / (365 * 86400), "risk_free_rate": rate,
            "stop_atr": float(params["stop_atr"]), "target_atr": [float(m) for m in params["target_atr"]],
            "min_risk_pct": float(params["min_risk_pct"]),
            **({"targets_r": [float(m) for m in params["targets_r"]]} if params.get("targets_r") else {}),
            "tick_size": float(contract.tick_size) if contract.tick_size else OPTION_TICK_FALLBACK,
            "tick_source": "instrument" if contract.tick_size else "fallback"}


def levels_from_inputs(inputs: dict) -> tuple[float, tuple[float, float, float], float, float] | None:
    """Pure pricing from ``level_inputs`` (no schedule, rates file, config or clock): (stop, three targets, implied
    volatility, underlying invalidation), or None when the entry's volatility cannot be solved or the levels are not
    ordered stop < entry < T1 < T2 < T3."""
    entry, spot, atr, strike = inputs["entry"], inputs["spot"], inputs["atr"], inputs["strike"]
    years, rate, option_type = inputs["years"], inputs["risk_free_rate"], inputs["option_type"]
    vol = implied_vol(entry, spot, strike, years, rate, option_type)
    if vol is None:
        return None
    sign = 1 if option_type == "CE" else -1
    tick = inputs.get("tick_size")
    stop_raw = bs_price(spot - sign * inputs["stop_atr"] * atr, strike, years, vol, rate, option_type)
    stop = round_premium(min(stop_raw, entry * (1 - inputs["min_risk_pct"] / 100)), round_down=True, tick=tick)
    if inputs.get("targets_r"):
        targets = tuple(round_premium(entry + m * (entry - stop), tick=tick) for m in inputs["targets_r"])
    else:
        targets = tuple(round_premium(bs_price(spot + sign * m * atr, strike, years, vol, rate, option_type), tick=tick)
                        for m in inputs["target_atr"])
    if not (stop < entry < targets[0] < targets[1] < targets[2]):
        return None
    return stop, targets, round(vol, 4), round(spot - sign * inputs["stop_atr"] * atr, 2)


def atr_levels(entry: float, spot: float, contract: Contract, at: datetime, atr: float,
               params: dict) -> tuple[float, tuple[float, float, float], float, float] | None:
    """The levels for an entry at ``at``: the dated config/market_rates.yaml rate (``params["risk_free_rate"]``
    overrides) and the schedule's expiry instant (shared.session.option_expiry_at). No schedule row -> None."""
    inputs = level_inputs(entry, spot, contract, at, atr, params)
    return None if inputs is None else levels_from_inputs(inputs)

"""Stage 3: the trigger's contract and, from the live ask, its levels.

The contract: options.choose_contract (the nearest expiry with ``options.min_sessions_to_expiry`` NSE sessions left,
options.session_eligible; the first out-of-the-money strike), for a My strategy over my_strategies.contracts_for (the
expiry it was tested with). The levels: options.premium_levels from the live ask (the underlying invalidation mapped to
the premium at the ask's implied volatility; targets ``options.targets_r`` x the premium risk); a My strategy's own
target is mapped the same way (options.premium_at). Pure.
"""
from __future__ import annotations

from datetime import date, datetime

from ideas.ideas import my_strategies
from ideas.ideas.options import Contract, OptionLevels, choose_contract, premium_at, premium_levels
from ideas.ideas.option_lane.fire import Trigger


def choose(trigger: Trigger, chain: list[Contract], day: date, params: dict, strategy=None) -> Contract | None:
    """The trigger's contract from its root's listed contracts (``chain``), None when none is eligible."""
    listed = my_strategies.contracts_for(strategy, chain, day) if strategy is not None else list(chain)
    return choose_contract(listed, trigger.spot, trigger.side, day, params)


def levels(trigger: Trigger, contract: Contract, ask: float, at: datetime, params: dict,
           strategy=None) -> tuple[OptionLevels, list[float]] | None:
    """(levels, targets) priced from the live ``ask``; None when the premium cannot be priced (no implied volatility, a
    stop that is not below the ask)."""
    held = bool(strategy is not None and strategy.holds_overnight)
    priced = premium_levels(ask, trigger.spot, trigger.invalidation, contract, at, params, far_backstop=held)
    if priced is None:
        return None
    targets = list(priced.targets)
    if trigger.target_level is not None:
        own = premium_at(trigger.target_level, contract, at, priced.implied_vol, params)
        if own is not None and own > priced.entry:
            targets = [own]
    return priced, targets

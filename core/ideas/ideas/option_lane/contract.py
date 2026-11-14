"""Stage 3: the trigger's contract and, from the live ask, its levels.

The contract: options.choose_contract_detailed (the baseline rule: the nearest expiry with
``options.min_sessions_to_expiry`` NSE sessions left, options.session_eligible; the first out-of-the-money strike), for a
My strategy over my_strategies.contracts_for (the expiry it was tested with); a scenario passes its own ``contract`` rule
(MM-MVP-016: expiry nearest / next, strike first_otm / atm / otm / itm / delta). The choice is recorded with the rejected
alternatives. The levels: options.premium_levels from the entry price (the live ask plus the configured slippage,
execution.entry_price: never the last traded price or the middle; the underlying invalidation mapped to the premium at
the ask's implied volatility; targets ``options.targets_r`` x the premium risk, a scenario's own ``exits.targets_r``); a
My strategy's own target is mapped the same way (options.premium_at). Pure.
"""
from __future__ import annotations

from datetime import date, datetime

from ideas.ideas import my_strategies
from ideas.ideas.options import OptionLevels, choose_contract_detailed, premium_at, premium_levels
from shared.contracts.option_contract import Contract
from ideas.ideas.option_lane.fire import Trigger


def choose(trigger: Trigger, chain: list[Contract], day: date, params: dict, strategy=None) -> Contract | None:
    """The trigger's contract from its root's listed contracts (``chain``), None when none is eligible."""
    return choose_detailed(trigger, chain, day, params, strategy)[0]


def choose_detailed(trigger: Trigger, chain: list[Contract], day: date, params: dict, strategy=None,
                    rule: dict | None = None) -> tuple[Contract | None, dict]:
    """(the contract, the record of the choice: rule, chosen, rejected alternatives, why none)."""
    listed = my_strategies.contracts_for(strategy, chain, day) if strategy is not None else list(chain)
    return choose_contract_detailed(listed, trigger.spot, trigger.side, day, params, rule)


def levels(trigger: Trigger, contract: Contract, ask: float, at: datetime, params: dict,
           strategy=None, targets_r: list | None = None) -> tuple[OptionLevels, list[float]] | None:
    """(levels, targets) priced from ``ask`` (the entry price); None when the premium cannot be priced (no implied
    volatility, a stop that is not below the entry). ``targets_r``: a scenario's own R multiples."""
    held = bool(strategy is not None and strategy.holds_overnight)
    if targets_r is not None:
        params = {**params, "options": {**params["options"], "targets_r": list(targets_r)}}
    priced = premium_levels(ask, trigger.spot, trigger.invalidation, contract, at, params, far_backstop=held)
    if priced is None:
        return None
    targets = list(priced.targets)
    if trigger.target_level is not None:
        own = premium_at(trigger.target_level, contract, at, priced.implied_vol, params)
        if own is not None and own > priced.entry:
            targets = [own]
    return priced, targets

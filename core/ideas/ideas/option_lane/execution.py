"""MM-MVP-018 (owner 11 Nov 2026): every lane alert is priced as it could be executed, never at the last traded price or
the middle of the spread.

* entry: the live ASK plus ``option_lane.execution.slippage_ticks`` of the contract's tick (a buyer pays the ask);
* exit: the live BID minus the same slippage (a seller gets the bid): what selling right now would give back;
* estimated execution cost per lot = (entry - exit now) x lot size = (ask - bid + 2 x slippage) x lot size: the spread
  crossed twice plus the slippage, the round trip's cost before charges;
* the quote's own timestamp is kept with the prices.

The lane's stop and targets are premium levels; a trader exits at the bid when they trade, so the cost above is what the
round trip loses to the spread on top of the move. Decision support only: MarketMind places no order. Pure.
"""
from __future__ import annotations

import math

from ideas.ideas.options import round_premium
from shared.contracts.money import rupees

ENTRY_BASIS, EXIT_BASIS = "ask", "bid"


class ExecutionConfigError(ValueError):
    """option_lane.execution is invalid: the lane fails closed and says why."""


def settings(params: dict) -> dict:
    """``option_lane.execution``: slippage_ticks (a whole number of ticks, 0-20). The block is required."""
    block = ((params or {}).get("option_lane") or {}).get("execution")
    if not isinstance(block, dict):
        raise ExecutionConfigError("option_lane execution settings could not be read")
    ticks = block.get("slippage_ticks")
    if isinstance(ticks, bool) or not isinstance(ticks, int) or not 0 <= ticks <= 20:
        raise ExecutionConfigError("option_lane execution slippage_ticks: a whole number from 0 to 20")
    return {"slippage_ticks": ticks}


def _tick(tick: float | None) -> float:
    from ideas.ideas.options import OPTION_TICK_FALLBACK
    return tick if tick and tick > 0 else OPTION_TICK_FALLBACK


def entry_price(ask: float, tick: float | None, cfg: dict) -> float:
    """The entry an alert shows: the ask plus the slippage (= the ask when slippage_ticks is 0)."""
    if not cfg["slippage_ticks"]:
        return ask
    return round_premium(ask + cfg["slippage_ticks"] * _tick(tick), tick=tick)


def costs(facts: dict, lot_size: float | None, tick: float | None, cfg: dict) -> dict:
    """The execution facts of one quote (``check.judge`` facts): the prices a trade would get, their basis and time,
    and the estimated round-trip cost per lot. Empty values when the quote had no bid and ask."""
    bid, ask = facts.get("bid"), facts.get("ask")
    out = {"entry_basis": ENTRY_BASIS, "exit_basis": EXIT_BASIS, "slippage_ticks": cfg["slippage_ticks"],
           "quote_at": facts.get("quote_at"), "entry_fill_estimate": None, "exit_fill_estimate_now": None,
           "est_cost_per_lot": None, "est_cost_words": None}
    if facts.get("judged_on") == "bars":   # a replay priced from a bar: no bid or ask, no fill estimate
        out.update(entry_basis="replay bar close (not a fill)", exit_basis="not recorded")
        return out
    if not isinstance(bid, (int, float)) or not isinstance(ask, (int, float)) or bid <= 0 or ask < bid:
        return out
    slip = cfg["slippage_ticks"] * _tick(tick)
    entry, exit_now = ask + slip, max(0.0, bid - slip)
    out.update(entry_fill_estimate=round(entry, 2), exit_fill_estimate_now=round(exit_now, 2))
    if lot_size and math.isfinite(lot_size) and lot_size > 0:
        cost = (entry - exit_now) * lot_size
        out.update(est_cost_per_lot=round(cost, 2), est_cost_words=f"round trip ~{rupees(cost)}/lot")
    return out

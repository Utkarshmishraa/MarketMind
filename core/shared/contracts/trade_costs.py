"""What one option trade pays on a round trip, in rupees: charges plus crossing the spread on both sides (the shared
formulas of ``option_charges``), and which spread figure that cost was read on. The Desk's plan cost line reads it."""
from __future__ import annotations

import option_charges


def round_trip_cost(entry: float, exit_price: float, quantity: int, costs: dict | None, exchange: str | None = None,
                    symbol: str | None = None, tick: float | None = None, *, at=None,
                    spread_pct: float | None = None) -> float | None:
    """T-3132 (finding 1): what the trade pays on a round trip ``entry`` -> ``exit_price``, in rupees: charges plus crossing
    the spread on both sides. ``spread_pct``: the contract's live quoted spread, % of mid, charged as half that percent of
    each side's premium; without it the measured table for this class, time and premium, labelled by ``cost_basis``. It
    does not narrow by moneyness: on the ideas' own quotes that cell read 1.10 % against 0.77 % quoted, the wider one 0.90 %.
    None: UNAVAILABLE."""
    charges = option_charges.round_trip(entry, exit_price, quantity, costs, exchange, symbol)
    sides = [option_charges.slippage_per_unit(p, None if spread_pct is None else p * spread_pct / 100.0, costs, tick,
                                              symbol, at) for p in (entry, exit_price)]
    if charges is None or None in sides:
        return None
    return round(charges + sum(sides) * quantity, option_charges.decimals(costs))


def cost_basis(entry: float, symbol: str | None, costs: dict | None, at, spread_pct: float | None) -> dict:
    """What a cost was read on: the live quote, or the measured friction table's cell with its sample."""
    if spread_pct is not None:
        return {"basis": "LIVE_QUOTE", "spread_pct": round(spread_pct, 3)}
    if ((costs or {}).get("slippage") or {}).get("friction_table"):
        cell = option_charges.friction_for(symbol, entry, at)
        if cell is None:
            return {"basis": option_charges.UNMEASURED}
        return {"basis": "FRICTION_TABLE", "cell": cell["cell"], "asked": cell["asked"], "half_spread_pct": cell["pct"],
                "n": cell["n"], "sessions": cell["sessions"], "sparse": cell["sparse"], "table": cell["table"]}
    return {"basis": "FALLBACK_PCT"}

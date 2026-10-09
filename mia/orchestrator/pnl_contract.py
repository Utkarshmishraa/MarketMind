"""T-620 (G8, D-04): the Orchestrator READS the Trade Tracker's per-leg P&L contract; it never computes a leg's gross,
charges or net itself.

The Tracker builds the contract once per leg (trade_tracker/fills_basis.py `pnl_contract`) and sends it on every
item of `/api/tracker/personal/positions` and `/api/tracker/personal/trades`. Readers here copy these named keys
through unchanged. Older field names that desk or Next.js views still read (`pnl`, `gross_pnl`, `net_pnl`,
`net_pnl_reason`, `charges`) are aliases of contract values, never a second calculation. An older Tracker without the
contract gives None with a reason, never 0.
"""
from __future__ import annotations

from typing import Any

FIGURES = ("gross_since_entry", "charges_since_entry", "net_since_entry", "pnl_today", "charges_today", "net_today")
KEYS = ("pnl_contract", "pnl_status", "charges_source", "square_off_charge",
        "gross_since_entry", "gross_since_entry_basis", "gross_since_entry_reason",
        "charges_since_entry", "charges_since_entry_basis", "charges_since_entry_reason", "charges_since_entry_parts",
        "net_since_entry", "net_since_entry_basis", "net_since_entry_reason",
        "pnl_today", "pnl_today_basis", "pnl_today_reason",
        "charges_today", "charges_today_scope", "charges_today_scope_reason", "charges_today_reason",
        "charges_today_parts",
        "net_today", "net_today_basis", "net_today_reason")
NO_CONTRACT = "this Trade Tracker build sends no P&L contract (T-620); figure unknown"


def contract_of(item: Any) -> dict:
    """The contract keys of one Tracker leg item. Missing contract -> every figure None with NO_CONTRACT."""
    item = item if isinstance(item, dict) else {}
    if not item.get("pnl_contract"):
        out = {k: None for k in KEYS}
        out.update({f"{f}_reason": NO_CONTRACT for f in FIGURES})
        return out
    return {k: item.get(k) for k in KEYS}


def closed_aliases(item: Any) -> dict:
    """Old closed-leg names as aliases of the contract (since-entry basis, as the Personal trades page shows)."""
    c = contract_of(item)
    return {"gross_pnl": c["gross_since_entry"], "net_pnl": c["net_since_entry"],
            "net_pnl_reason": c["net_since_entry_reason"], "charges": c["charges_since_entry"],
            "charges_reason": c["charges_since_entry_reason"]}

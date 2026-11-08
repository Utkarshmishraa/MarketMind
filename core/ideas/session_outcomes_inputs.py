"""The two inputs the session-outcomes read model (ideas/session_outcomes.py) is built with in the day review, the paper
ledger's evening rows and the game plan: the cost model and the Tracker's personal positions. T-3266: moved here from
session_outcomes_router.py when GET /api/ideas/session-outcomes (read only by the old Desk) was deleted. Read only."""
from __future__ import annotations

import logging

_log = logging.getLogger(__name__)   # routed to the central Operations collector by shared.observability


def outcome_costs() -> dict | None:
    """The option charges cost model, or None (no cost model: rupees stay null rather than guessed)."""
    try:
        from option_charges import load_costs
        return load_costs()
    except Exception as exc:  # noqa: BLE001 - an unreadable cost model is said by the null rupees, never guessed
        _log.warning("session_outcomes_cost_config_unavailable error=%s", type(exc).__name__)
        return None


async def outcome_positions(tracker_url: str | None) -> tuple[list[dict] | None, str | None]:
    """T-861: the Tracker's personal positions (open and closed today) for the taken-vs-not match, or (None, reason),
    from the one kept Tracker positions answer the risk reads share (risk_budget_router.fetch_positions)."""
    from ideas.risk_budget_router import fetch_positions
    body, reason = await fetch_positions(tracker_url)
    return (body["items"], None) if body is not None else (None, reason)

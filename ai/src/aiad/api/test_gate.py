"""8 Oct 2026 (live-demo rule): AIAD's one test-mode state for the Trade desk.

MIA's Orchestrator owns the answer (GET /api/orchestrator/test-mode: its session engine, the NSE holiday calendar and
session_schedule.yaml). Replay / TEST ideas are offered only when MIA says TEST data is available, i.e. outside market
hours; during the session, or when MIA cannot be asked, the gate is closed (fails closed) and replay is refused."""
from __future__ import annotations

from typing import Any

from aiad.intelligence.connectors.mia import ConnectorError

PATH = "/api/orchestrator/test-mode"
LABEL = "TEST / HISTORICAL REPLAY"


def gate(body: Any) -> dict:
    """{available, market_live, reason, label} from MIA's /test-mode body (None / junk -> closed)."""
    if not isinstance(body, dict):
        return {"available": False, "market_live": None, "label": LABEL,
                "reason": "TEST data is off: MIA did not report the market session (live data only)."}
    available = body.get("active") is True if "available" not in body else body.get("available") is True
    why = str(body.get("reason") or "UNKNOWN").lower().replace("_", " ")
    return {"available": available, "label": str(body.get("label") or LABEL),
            "market_live": body.get("market_live") if isinstance(body.get("market_live"), bool) else None,
            "reason": "" if available else str(body.get("disabled_reason") or f"TEST data is off: {why}.")}


def status(connector: Any) -> dict:
    try:
        body = connector._get(PATH)   # read-only allowlisted GET (connectors/mia.py ALLOWED_GET)
    except ConnectorError:
        body = None
    return gate(body)

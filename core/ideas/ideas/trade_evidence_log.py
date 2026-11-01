"""T-2591 (target architecture 03, rule 4): a trade's advice assessment is kept apart from its trade facts.

Personal Trades (the trades service) holds facts only: fills, quantities, prices, P&L. The advice is separate: the
advisory levels live in the Tracker's own ``personal_trade_advice`` record (T-1185 / T-1828), and the assessment of a
trade against its linked idea (``trade_attribution.evidence_state``, T-1186: SUPPORTED / CONTRADICTED / NO_ALERT /
INSUFFICIENT / STALE / INVALIDATED with its checks and rule version) was only computed on read and lost. Here it is
kept in its own append-only record, ``trade_evidence_log`` in the ideas database (persistence migration 7): one row
per change of a position's assessment, written by the monitor's worker pass (never by a browser read), never by the
trades service and never into a trade. The trade links to it read-only: the monitor row's ``evidence.record`` is the
read route ``GET /api/ideas/personal/trade-evidence/{position_id}``.

Recording only: nothing approves, sizes, alerts or orders from it, and no decision path reads it.
"""
from __future__ import annotations

import json
import logging
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException, Path, Query

_log = logging.getLogger(__name__)   # routed to the central Operations collector by shared.observability
ROUTE = "/api/ideas/personal/trade-evidence/{position_id}"
COLUMNS = ("state", "reason", "version", "idea_id", "association", "checks_json")


def record_url(position_id: str) -> str:
    """The read-only link a trade carries to its assessment record."""
    return ROUTE.replace("{position_id}", str(position_id))


def _row_of(evidence: dict) -> tuple:
    checks = json.dumps(evidence.get("checks") or {}, sort_keys=True, separators=(",", ":"), default=str)
    return (str(evidence.get("state") or ""), evidence.get("reason"), evidence.get("version"), evidence.get("idea_id"),
            evidence.get("association"), checks)


def record_in(conn, active: list[dict], now: datetime) -> int:
    """Append a row for every open position whose assessment differs from its newest stored one. Returns rows written."""
    written = 0
    at = now.astimezone(timezone.utc).isoformat()
    for row in active or []:
        position_id, evidence = row.get("position_id"), row.get("evidence")
        if not position_id or not isinstance(evidence, dict) or not evidence.get("state"):
            continue
        values = _row_of(evidence)
        last = conn.execute(f"SELECT {','.join(COLUMNS)} FROM trade_evidence_log WHERE position_id=? "
                            "ORDER BY id DESC LIMIT 1", (str(position_id),)).fetchone()
        if last is not None and tuple(last) == values:
            continue
        conn.execute(f"INSERT INTO trade_evidence_log (position_id, at, {','.join(COLUMNS)}) VALUES (?,?,?,?,?,?,?,?)",
                     (str(position_id), at, *values))
        written += 1
    return written


def record(store, active: list[dict] | None, now: datetime) -> int:
    """The worker pass's write (LIVE only, positions read). Never raises into the monitor build."""
    if not active or getattr(store, "mode", "LIVE") != "LIVE":
        return 0
    try:
        from ideas.ideas import journal
        journal.ensure_schema(store)   # persistence migrations (migration 7 creates the table)
        with store.connect() as conn:
            return record_in(conn, active, now)
    except Exception:  # noqa: BLE001 - a failed record is retried on the next pass; the read is unchanged
        _log.warning("trade_evidence_record_failed", exc_info=True)
        return 0


def history(conn, position_id: str, limit: int = 50) -> list[dict]:
    """The position's assessments, newest first (at most 200: one page of history)."""
    rows = conn.execute(f"SELECT at, {','.join(COLUMNS)} FROM trade_evidence_log WHERE position_id=? "
                        "ORDER BY id DESC LIMIT ?", (str(position_id), max(1, min(200, int(limit))))).fetchall()
    return [{"at": r[0], "state": r[1], "reason": r[2], "version": r[3], "idea_id": r[4], "association": r[5],
             "checks": json.loads(r[6] or "{}")} for r in rows]


def build_router(store) -> APIRouter:
    router = APIRouter()

    @router.get(ROUTE)
    def trade_evidence(position_id: str = Path(..., min_length=1, max_length=120),
                       limit: int = Query(50, ge=1, le=200)) -> dict:
        """A trade's assessment record (advice, apart from its trade facts), newest first. Read-only."""
        from ideas.ideas import journal
        try:
            journal.ensure_schema(store)
            with store.connect() as conn:
                items = history(conn, position_id, limit)
        except Exception as exc:  # noqa: BLE001 - an unreadable record says so, never an empty "no assessment"
            raise HTTPException(503, "The trade's assessment record could not be read; check Operations.") from exc
        return {"position_id": position_id, "items": items, "count": len(items), "read_only": True,
                "about": "How this trade lines up with its linked idea, each time that changed. Advice, kept apart "
                         "from the trade's facts; never an order."}

    return router

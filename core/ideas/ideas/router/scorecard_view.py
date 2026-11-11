"""Ideas router: GET /api/ideas/paper-scorecard (owner 12 Nov 2026), the options lane's session scorecard for Backtest >
Paper: alerts fired; T1 hit, stopped, time exit + / -, still open; the result after costs under the base and stress
execution models; split by scenario, regime and family. The figures are the nightly job's (backtest.research.scorecard,
one JSON file per session in the jobs-owned volume, read-only here); this read only picks the file and trims it to the
compact table: no computation, no store read. SIMULATED / PAPER, no personal data, nothing approved or placed."""
from __future__ import annotations

import asyncio
import json
import os
import re
from pathlib import Path
from types import SimpleNamespace

from fastapi import APIRouter, HTTPException, Query

SCORECARD_ENV = "MIA_SCORECARD_DIR"   # = backtest.research.scorecard.SCORECARD_ENV (ideas does not import the research)
SHOWN = ("alerts", "t1", "stopped", "time_positive", "time_negative", "open", "unknown", "paper_net", "base", "stress")
_DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def folder() -> Path | None:
    named = os.getenv(SCORECARD_ENV, "").strip()
    return Path(named) if named else None


def _trim(block: dict) -> dict:
    return {k: block.get(k) for k in SHOWN}


def read(base: Path | None, session: str | None) -> dict:
    """The newest scorecard (or ``session``'s), trimmed to totals and splits; a state word when there is none."""
    if base is None:
        return {"status": "UNAVAILABLE", "reason": f"the scorecard folder is not set on this service ({SCORECARD_ENV})"}
    files = sorted(p for p in base.glob("*.json") if _DAY.match(p.stem)) if base.is_dir() else []
    if session:
        files = [p for p in files if p.stem == session]
    if not files:
        return {"status": "EMPTY", "reason": "no session scorecard yet: the nightly job writes one after the close",
                "sessions": []}
    card = json.loads(files[-1].read_text(encoding="utf-8"))
    return {"status": "OK", "session": card.get("session"), "label": card.get("label"),
            "decision_support": card.get("decision_support"), "totals": _trim(card.get("totals") or {}),
            "splits": {k: {g: _trim(b) for g, b in (v or {}).items()} for k, v in (card.get("splits") or {}).items()},
            "sessions": [p.stem for p in files][-10:] if not session else [session]}


def register(router: APIRouter, ctx: SimpleNamespace) -> None:
    @router.get("/api/ideas/paper-scorecard")
    async def paper_scorecard(session: str | None = Query(default=None)):
        if session is not None and not _DAY.match(session):
            raise HTTPException(422, "session: YYYY-MM-DD")
        try:
            return await asyncio.to_thread(read, folder(), session)
        except (OSError, ValueError) as exc:   # an unreadable file: the card says so, nothing else depends on it
            raise HTTPException(503, "Session scorecard unavailable; check Operations.") from exc

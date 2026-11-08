"""T-3144: GET /api/ideas/my-strategies, the owner's live setups (config/my_strategies.yaml) and their forward results. Owner only,
twice: the front door (front-door-routes.json private.refused) and here the mark only the web server sets. Read only: the forward
figures are the paper ledger's rows (written after the close) and today's stored ideas; nothing here decides anything.
"""
from __future__ import annotations

import asyncio
from pathlib import Path

from fastapi import APIRouter, HTTPException, Query, Request

from ideas import ask_contract, clock as clk, my_strategies_day as day_store
from ideas.http_perf import off_loop_json
from ideas.ideas import my_strategies as my
from ideas.paper_ledger import PaperLedger, ledger_path

OWNER_ONLY = "Only the owner's own browser can read My strategies."


def view(ledger: PaperLedger, today_counts: dict[str, int]) -> dict:
    settings = my.load()
    forward = my.forward_results(day_store.ledger_rows(ledger))
    rows = []
    for s in settings.strategies:
        graded = my.grade_now(s, forward.get(s.family))   # T-3233: the grade with its record, the forward record joined
        rows.append({"id": s.id, "name": s.name, "family": s.family, "enabled": s.enabled and settings.enabled,
                     "grade": graded["grade"], "grade_word": graded["word"], "grade_label": graded["label"], "grade_forward": graded["forward"],
                     "direction": "breakout" if s.direction > 0 else "breakdown", "universe": s.universe,
                     "live_note": s.live_note, "weight": s.weight, "watchlist": None if s.watchlist is None else sorted(s.watchlist), "timeframe_minutes": s.minutes, "average": s.config["ema"]["average"], "fast": s.config["ema"]["fast"],
                     "slow": s.config["ema"]["slow"], "evidence": s.evidence, "backtest": s.backtest,
                     "nightly": my.nightly_of(s.family),   # T-3244: the research library's nightly figure and date (memoised per file state)
                     "forward": forward.get(s.family), "today": today_counts.get(s.family, 0)})
    return {"line": settings.line, "enabled": settings.enabled, "strategies": rows, "problems": list(settings.problems),
            "basis": "Forward results: paper ideas with a recorded quote, after costs, from the paper ledger after each close. "
                     "Against the backtest figure: that figure is research; each setup's grade says what it found, joined to its forward record."}


def build_router(trading_db: "str | Path", live) -> APIRouter:
    router = APIRouter()
    ledger = PaperLedger(ledger_path(trading_db))

    def today_counts() -> dict[str, int]:
        with live.connect() as conn:
            found = conn.execute("SELECT family, COUNT(*) AS n FROM ideas WHERE opened_session=? AND family LIKE ? GROUP BY family",
                                 (clk.today().isoformat(), f"{my.FAMILY_PREFIX}%")).fetchall()
        return {r["family"]: r["n"] for r in found}

    @router.get("/api/ideas/my-strategies")
    @off_loop_json
    async def my_strategies_view(request: Request):
        if request.headers.get(ask_contract.OWNER_READ_HEADER) != "1":
            raise HTTPException(403, OWNER_ONLY)
        return await asyncio.to_thread(lambda: view(ledger, today_counts()))

    @router.get("/api/ideas/my-strategies/day")
    @off_loop_json
    async def my_strategies_day(request: Request, date: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")):
        """The stored end-of-day comparison (ideas.my_strategies_day, an after-close job): the latest session, or ``date``."""
        if request.headers.get(ask_contract.OWNER_READ_HEADER) != "1":
            raise HTTPException(403, OWNER_ONLY)
        return await asyncio.to_thread(day_store.read_day, ledger, date)

    return router

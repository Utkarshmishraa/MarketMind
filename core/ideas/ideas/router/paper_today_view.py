"""Ideas router: GET /api/ideas/paper-today (T-3068), the session's paper trades for Backtest > Paper. A light read: the
rows are the Desk's kept session list (no store read of its own), the prices the display quote read that never waits,
the costs the paper ledger's one cost call (ideas/ideas/paper_today.py). Read only, PAPER only: no personal data."""
from __future__ import annotations

import asyncio
import json
import logging
from types import SimpleNamespace

from fastapi import APIRouter, HTTPException, Request

from ideas import clock as clk
from ideas.http_perf import off_loop_json
from ideas.ideas import liquidity, paper_today
from ideas.ideas.store import LATEST_SESSION
from ideas.paper_ledger import cost_base, load_costs_config

_log = logging.getLogger(__name__)


def _costs(session: str | None) -> tuple[dict | None, dict | None]:
    """(costs.yaml, the session's paper cost basis). An unreadable file: (None, None), the rows then say so."""
    try:
        return load_costs_config(), cost_base(session)
    except Exception as exc:  # noqa: BLE001 - a broken cost file never fakes a rupee figure
        _log.warning("paper_today_costs_unavailable error=%s", type(exc).__name__)
        return None, None


def register(router: APIRouter, ctx: SimpleNamespace) -> None:
    kept: dict = {"body": None, "items": []}   # the kept list body and its parse: parsed once per body

    @router.get("/api/ideas/paper-today")
    @off_loop_json
    async def paper_today_read(request: Request):
        try:
            body = await ctx.desk_session_list(request)
            if body is not kept["body"]:
                items = (await asyncio.to_thread(json.loads, body)).get("items") or []
                kept.update(body=body, items=items)
            items = kept["items"]
            session = await asyncio.to_thread(ctx.live.resolve_session, LATEST_SESSION)
            costs_cfg, base = await asyncio.to_thread(_costs, session)
            quotes = await liquidity.prefetch_contract_quotes(paper_today.open_contracts(items), wait=False)
        except Exception as exc:  # noqa: BLE001 - the card says the read failed; nothing else depends on it
            _log.warning("paper_today_failed error=%s", type(exc).__name__)
            raise HTTPException(503, "Paper trades unavailable; check Operations.") from exc
        now = clk.now()
        return paper_today.build_body(items, quotes, session, costs_cfg, base, now, liquidity.quiet_since(now) is not None,
                                      clk.today().isoformat())

"""Ideas router: GET /api/ideas/paper-today (T-3068), the session's paper trades for Backtest > Paper. A light read: the
rows are the Desk's kept session list (no store read of its own), the prices the display quote read that never waits,
the costs the paper ledger's one cost call (ideas/ideas/paper_today.py). Read only, PAPER only: no personal data."""
from __future__ import annotations

import asyncio
import json
import logging
import threading
from datetime import timedelta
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


def _closed_fills(store, items: list[dict], session: str | None, costs_cfg: dict | None) -> dict:
    """T-3132 (finding 5): {idea_id: {entry_fill, exit_fill}} of the session's closed ideas, from the session outcomes read
    model, the same fills the evening's ledger stores. Closed fills do not change, so each is resolved once a session; an
    unreadable tape or store leaves the row on card prices, labelled by price_result, never a blocked read.

    T-3222 (paper-today p95 1.76 s in session): every read after an idea closed (a new closed id, then for two tape
    windows while its exit fill was young) waited for a whole-session outcomes build (up to 2,000 ideas with their events,
    the stop tape). Only the session's first resolution waits now; later ones run behind the read, one at a time, and the
    read answers the fills resolved so far (a row not resolved yet is priced at the card and says so)."""
    ids = frozenset(i.get("idea_id") for i in items if paper_today.state_of(i) == paper_today.CLOSED)
    if not ids or not session:
        return {}
    with _FILLS_LOCK:
        if _FILLS_HELD.get("session") != session:
            _FILLS_HELD.clear()
            _FILLS_HELD.update(session=session, fills={}, young={}, tried=None, running=False)
        due = ids != _FILLS_HELD["tried"] or bool(_FILLS_HELD["young"])
        first = _FILLS_HELD["tried"] is None
        behind = due and not first and not _FILLS_HELD["running"]
        if behind:
            _FILLS_HELD["running"] = True
    if due and first:
        _resolve_fills(store, session, ids, costs_cfg)
    elif behind:
        _start_behind(store, session, ids, costs_cfg)
    with _FILLS_LOCK:
        return {**_FILLS_HELD.get("fills", {}), **_FILLS_HELD.get("young", {})}


def _resolve_fills(store, session: str, ids: frozenset, costs_cfg: dict | None, behind: bool = False) -> None:
    """One whole-session outcomes build: closed fills settled past two tape windows are kept for the session, younger
    ones are asked again on a later read."""
    from datetime import date

    from ideas import session_outcomes
    try:
        report = session_outcomes.build(store, date.fromisoformat(session), costs_cfg, limit=2000)
    except Exception as exc:  # noqa: BLE001 - the card still shows, at the card's prices and saying so
        _log.warning("paper_today_fills_unavailable error=%s", type(exc).__name__)
        report = None
    with _FILLS_LOCK:
        if behind and _FILLS_HELD.get("session") == session:
            _FILLS_HELD["running"] = False
        if report is None or _FILLS_HELD.get("session") != session:
            return
        held, young = _FILLS_HELD["fills"], _FILLS_HELD["young"]
        young.clear()
        settled_before = clk.now() - timedelta(seconds=2 * session_outcomes.STOP_TAPE_WINDOW_S)
        for row in report["items"]:
            if row.get("idea_id") in ids and (row.get("exit_fill") or {}).get("price") is not None:
                fills = {"entry_fill": row.get("entry_fill"), "exit_fill": row.get("exit_fill")}
                # the first quote after a just-closed exit may not be on the tape yet: asked again on a later read
                closed_at = session_outcomes._at(row.get("exit_at"))
                (held if closed_at is not None and closed_at < settled_before else young)[row["idea_id"]] = fills
        _FILLS_HELD["tried"] = ids


_FILLS_HELD: dict = {}
_FILLS_LOCK = threading.Lock()


def _start_behind(store, session: str, ids: frozenset, costs_cfg: dict | None) -> None:
    threading.Thread(target=_resolve_fills, args=(store, session, ids, costs_cfg, True), daemon=True,
                     name="paper-today-fills").start()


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
            fills = await asyncio.to_thread(_closed_fills, ctx.live, items, session, costs_cfg)
        except Exception as exc:  # noqa: BLE001 - the card says the read failed; nothing else depends on it
            _log.warning("paper_today_failed error=%s", type(exc).__name__)
            raise HTTPException(503, "Paper trades unavailable; check Operations.") from exc
        now = clk.now()
        return paper_today.build_body(items, quotes, session, costs_cfg, base, now, liquidity.quiet_since(now) is not None,
                                      clk.today().isoformat(), fills)

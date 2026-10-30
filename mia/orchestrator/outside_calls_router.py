"""T-2218: the OUTSIDE benchmark routes (contract: orchestrator/outside_calls.py). PAPER / SIMULATED, decision support
only: never an order, never an approval, never mixed into MarketMind's own paper scores or the backtest.

GET  /api/orchestrator/outside-calls?weeks=4   the pasted calls with their paper result and the comparison (read only)
POST /api/orchestrator/outside-calls/parse     what a pasted text (or a searched contract) parses to, with MarketMind's
                                               rule checks on one quote (nothing is written)
POST /api/orchestrator/outside-calls           save one confirmed call as WATCHING or BOUGHT (append-only; behind the
                                               service token, T-1190)
T-2435 your watchlist (orchestrator/outside_watchlist.py):
GET  /api/orchestrator/outside-calls/search?q=NIFTY 22750 CE   contracts of the instrument list already in memory
GET  /api/orchestrator/outside-calls/watchlist                 the open watchlist cards (price, levels, checks, position)
POST /api/orchestrator/outside-calls/{call_id}/mark            one append-only mark: BOUGHT, CLOSED, WITHDRAWN, WATCHING
"""
from __future__ import annotations

import asyncio
import logging
from pathlib import Path

from fastapi import APIRouter, Body, HTTPException, Query

from orchestrator import clock as clk
from orchestrator import outside_calls, outside_watchlist
from orchestrator.paper_ledger import PaperLedger, ledger_path

_log = logging.getLogger(__name__)


def build_router(trading_db: "str | Path", ledger: PaperLedger | None = None, watch_market=None,
                 tracker_url: str | None = None, quote_read=None, regime_source=None) -> APIRouter:
    """``watch_market``: the Orchestrator's instrument catalogue (orchestrator/watch_market.py; None in old tests);
    ``quote_read(contracts, wait)``: liquidity.prefetch_contract_quotes (injected by tests); ``regime_source()``: the
    regime the ideas are stamped with (IdeaStore.regime_source; None = the market view says unknown)."""
    router = APIRouter()
    store = ledger or PaperLedger(ledger_path(trading_db))

    async def regime() -> dict | None:
        if regime_source is None:
            return None
        try:
            return await asyncio.to_thread(regime_source)
        except Exception:  # noqa: BLE001 - the market view then says it is unknown
            _log.warning("outside_calls_regime_unavailable", exc_info=True)
            return None

    async def catalogue() -> list[dict] | None:
        if watch_market is None:
            return None
        try:
            return await watch_market.catalogue()
        except ValueError as exc:
            _log.warning("outside_calls_catalogue_unavailable error=%s", exc)
            return None

    async def quotes(contracts: list[dict], wait: bool) -> dict:
        if quote_read is not None:
            return await quote_read(contracts, wait)
        from orchestrator.ideas import liquidity
        return await liquidity.prefetch_contract_quotes(contracts, wait=wait)

    async def contract_of(body: dict, rows: list[dict] | None) -> dict | None:
        token = body.get("instrument_token")
        if token in (None, ""):
            return None
        try:
            token = int(token)
        except (TypeError, ValueError) as exc:
            raise HTTPException(422, "instrument_token must be a number") from exc
        found = [r for r in rows or [] if r.get("instrument_token") == token]
        if not found:
            raise HTTPException(404 if rows else 503, "the contract is not in today's Kite instrument list"
                                if rows else "the Kite instrument list is not loaded yet; try again shortly")
        return found[0]

    async def checks(call: dict, rows: list[dict] | None) -> dict:
        """ONE on-demand quote for the contract through the existing read (stream, then one Insight request under the
        shared limiter, single flight and backoff; the stored quote off-market), then the rule checks."""
        contract = outside_watchlist.contract_of_call(call, rows)
        now = clk.now(clk.IST)
        view = await regime()
        if contract is None:
            return outside_watchlist.verdict(call, None, None, now, view)
        try:
            answers = await quotes([{k: contract.get(k) for k in ("tradingsymbol", "instrument_token", "lot_size",
                                                                   "strike", "option_type")}], True)
            answer = (answers or {}).get(contract["tradingsymbol"])
        except Exception as exc:  # noqa: BLE001 - the checks then say there is no price
            answer = (None, f"price read failed ({type(exc).__name__})")
        return outside_watchlist.verdict(call, contract, answer, now, view)

    @router.get("/api/orchestrator/outside-calls")
    async def outside_calls_view(weeks: int = Query(4, ge=1, le=26), months: int | None = Query(None, ge=1, le=12)):
        try:
            return await asyncio.to_thread(outside_calls.compare_view, trading_db, store, weeks, months)
        except Exception as exc:
            _log.warning("outside_calls_view_failed error=%s", type(exc).__name__)
            raise HTTPException(503, "Outside calls unavailable; check Operations.") from exc

    @router.get("/api/orchestrator/outside-calls/search")
    async def outside_calls_search(q: str = Query("", max_length=80)):
        rows = await catalogue()
        if rows is None:
            raise HTTPException(503, "the Kite instrument list is not loaded yet; try again shortly")
        items = outside_watchlist.search(rows, q, clk.today())
        return {"items": items, "query": q, "source": "Kite instrument list (in memory; no Kite call per search)"}

    @router.get("/api/orchestrator/outside-calls/watchlist")
    async def outside_calls_watchlist():
        rows = await catalogue()

        async def positions():
            from orchestrator.risk_budget_router import fetch_positions
            return await fetch_positions(tracker_url)
        try:
            return await outside_watchlist.view(trading_db, rows, lambda c: quotes(c, False),
                                                positions if tracker_url else None, regime=await regime())
        except Exception as exc:
            _log.warning("outside_watchlist_view_failed error=%s", type(exc).__name__)
            raise HTTPException(503, "Your watchlist is unavailable; check Operations.") from exc

    @router.post("/api/orchestrator/outside-calls/parse")
    async def outside_calls_parse(body: dict = Body(...)):
        rows = await catalogue()
        try:
            out = outside_calls.preview(body, await contract_of(body, rows), rows)
        except outside_calls.CallError as exc:
            raise HTTPException(exc.status, exc.problem) from exc
        if out.get("ok"):
            out["verdict"] = await checks(out["call"], rows)
        return out

    @router.post("/api/orchestrator/outside-calls")
    async def outside_calls_save(body: dict = Body(...)):
        rows = await catalogue()
        contract = await contract_of(body, rows)
        try:
            saved = await asyncio.to_thread(outside_calls.save, trading_db, body, contract, rows)
        except outside_calls.CallError as exc:
            raise HTTPException(exc.status, exc.problem) from exc
        except Exception as exc:
            _log.warning("outside_call_save_failed error=%s", type(exc).__name__)
            raise HTTPException(503, "The call could not be saved; check Operations.") from exc
        saved["verdict"] = await checks(saved["call"], rows)
        return {"ok": True, "call": saved}

    @router.post("/api/orchestrator/outside-calls/{call_id}/mark")
    async def outside_calls_mark(call_id: str, body: dict = Body(...)):
        try:
            return {"ok": True, "mark": await asyncio.to_thread(outside_calls.mark, trading_db, call_id, body)}
        except outside_calls.CallError as exc:
            raise HTTPException(exc.status, exc.problem) from exc

    return router

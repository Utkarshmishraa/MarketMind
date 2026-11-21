"""T-4130: the dry-run order path's feed and read API in the trades service.

Feed: the paper ledger's session rows come from the ideas service (GET /api/ideas/paper-ledger/sessions/{day}, the
ledger's own read: ideas/paper_ledger_router.py), the same base URL the Tracker already reads ideas on
(ORCHESTRATOR_API_BASE_URL). That GET is the only HTTP call of the dry-run path, and it is a READ of MarketMind's own
ideas service: the order intents (trades/dry_run_orders.py) and the book (trades/dry_run_book.py) hold no HTTP client.
The session is the one session rule's (shared.session): today while prices can move, else the session whose close
began the quiet spell.

Read API (SIMULATED, mode DRY_RUN, nothing sent):
  GET  /api/trades/dry-run/orders?session=YYYY-MM-DD    every dry-run order of the day: request, simulated response
  GET  /api/trades/dry-run/summary?session=YYYY-MM-DD   orders, simulated fills, slippage vs planned, simulated P&L
  GET  /api/trades/dry-run/reconcile?session=YYYY-MM-DD the reconciliation plan on the day's dry-run record (stage 0 of D-015:
                                                        a self-check against the simulated order book; no broker is read)
  POST /api/trades/dry-run/run?session=YYYY-MM-DD       build the day's new orders now (the service token guards it)"""
from __future__ import annotations

import asyncio
import logging
import os
from datetime import date, datetime, timezone
from typing import Any

import httpx
from fastapi import APIRouter, HTTPException, Query

from trades import dry_run_book, dry_run_orders, order_controls, risk_engine

log = logging.getLogger("trades.personal_trades")
LEDGER_PATH = "/api/ideas/paper-ledger/sessions/{session}"


def ideas_base() -> str:
    return os.getenv("ORCHESTRATOR_API_BASE_URL", "http://127.0.0.1:8001").rstrip("/")


def session_now(now: datetime) -> date:
    """Today (IST) while prices can move; else the session whose F&O close began the quiet spell (shared.session)."""
    from shared import session as clock
    quiet = clock.quiet_since(now)
    if quiet is None:
        return now.astimezone(clock.IST).date()
    return quiet.astimezone(clock.IST).date()


async def ledger_rows(client: httpx.AsyncClient, session: str) -> list[dict] | None:
    """The session's paper-ledger rows, or None when the ledger read failed or is UNAVAILABLE (nothing is built then)."""
    try:
        response = await client.get(ideas_base() + LEDGER_PATH.format(session=session), params={"kind": "LIVE"})
        response.raise_for_status()
        body = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        log.warning("Dry run: the paper ledger for %s could not be read (%s); nothing built.", session,
                    type(exc).__name__)
        return None
    if not isinstance(body, dict) or body.get("status") != "OK" or not isinstance(body.get("items"), list):
        return None
    return body["items"]


class DryRunFeed:
    """One pass = read the session's paper rows and build their new dry-run orders (trades/dry_run_book.run_session)."""

    def __init__(self, repo, config_loader=dry_run_orders.load_config, costs_loader=None,
                 limits_loader=risk_engine.load_limits, freeze_loader=order_controls.load_freeze_limits):
        self.repo, self.config_loader = repo, config_loader
        self.limits_loader, self.freeze_loader = limits_loader, freeze_loader
        self.costs_loader = costs_loader or _costs
        self.last: dict[str, Any] = {}
        self.beat = lambda: None

    async def pass_once(self, client: httpx.AsyncClient, session: str) -> dict:
        cfg = self.config_loader()
        if dry_run_orders.refusal_of_mode(cfg) == dry_run_orders.DISABLED:
            self.last = {"session": session, "status": "OFF"}
            return self.last
        rows = await ledger_rows(client, session)
        if rows is None:
            self.last = {"session": session, "status": "UNAVAILABLE", "reason": "paper ledger read failed"}
            return self.last
        slippage = dry_run_book.model_slippage(self.costs_loader())
        result = await asyncio.to_thread(self._run, session, rows, cfg, slippage)
        self.last = {**result, "status": "OK", "at": datetime.now(timezone.utc).isoformat()}
        return self.last

    def _run(self, session: str, rows: list[dict], cfg: dict | None, slippage) -> dict:
        return dry_run_book.run_session(self.repo, session, rows, cfg, slippage, limits=self.limits_loader(),
                                        freeze=self.freeze_loader())

    def poll_seconds(self) -> float:
        cfg = self.config_loader()
        return float(cfg["poll_seconds"]) if cfg else 300.0


def _costs() -> dict:
    from option_charges import load_costs
    return load_costs()


def _session(value: str | None, now: datetime | None = None) -> str:
    if value is None:
        return session_now(now or datetime.now(timezone.utc)).isoformat()
    try:
        return date.fromisoformat(value).isoformat()
    except ValueError as exc:
        raise HTTPException(422, "session must be YYYY-MM-DD") from exc


def dry_run_router(feed: DryRunFeed) -> APIRouter:
    router = APIRouter()

    @router.get("/api/trades/dry-run/orders")
    async def dry_run_orders_day(session: str | None = Query(default=None, description="YYYY-MM-DD")) -> dict:
        return await asyncio.to_thread(dry_run_book.day_view, feed.repo, _session(session))

    @router.get("/api/trades/dry-run/summary")
    async def dry_run_summary(session: str | None = Query(default=None, description="YYYY-MM-DD")) -> dict:
        return await asyncio.to_thread(dry_run_book.summary, feed.repo, _session(session))

    @router.get("/api/trades/dry-run/reconcile")
    async def dry_run_reconcile(session: str | None = Query(default=None, description="YYYY-MM-DD")) -> dict:
        return await asyncio.to_thread(dry_run_book.reconcile_day, feed.repo, _session(session), datetime.now(timezone.utc))

    @router.post("/api/trades/dry-run/run")
    async def dry_run_now(session: str | None = Query(default=None, description="YYYY-MM-DD")) -> dict:
        async with httpx.AsyncClient(timeout=20) as client:
            return await feed.pass_once(client, _session(session))

    return router

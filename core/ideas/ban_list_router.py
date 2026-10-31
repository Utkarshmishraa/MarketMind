"""T-396: F&O ban-list state for the Session page, the "Retry NSE fetch" button and the attempt ledger.

GET  /api/orchestrator/ban-list/state     today's list (source, the file's trade date, fetched_at, count, names), the
                                          attempts that concern it (each with its error) and the check: PASS / WARN /
                                          FAIL / N/A. WARN (D-35, user 9 Oct 2026): today's list missing, the
                                          previous trading day's list is shown for information (basis PREVIOUS_DAY
                                          + label) and stock F&O ideas are blocked until today's loads. FAIL (closed): no
                                          list from the last 3 trading days on a (possibly) trading day.
POST /api/orchestrator/ban-list/fetch     one polite fetch of NSE fo_secban.csv now (one request, slot timeout),
                                          refused within `retry_min_gap_seconds` of the last attempt and while one runs.
POST /api/orchestrator/ban-list/attempts  the timer / nightly job records its attempt (OK or FAILED with the error).
POST /api/orchestrator/ban-list/mwpl      T-2284: the after-close combined_oi job pushes NSE Clearing's MWPL / FutEq OI
                                          rows of one trade date (as_of = the file's own date); every row is checked
                                          first, a bad one refuses the whole file (nothing written).
GET  /api/orchestrator/ban-list/mwpl      the newest stored MWPL trade date, row count and source.

All writes sit behind the app-wide cross-site guard (shared.observability.web_guard). Nothing here touches a broker.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import date, datetime, timezone
from typing import Callable

from fastapi import APIRouter, HTTPException

from ideas import ban_list as ban_mod

_log = logging.getLogger(__name__)
TIMER_TRIGGERS = ("TIMER", "BATCH")   # RETRY is recorded only by POST /fetch itself


def _events_config() -> dict:
    from market_events.store import load_config
    try:
        return load_config()
    except (OSError, ValueError):
        return {}


def _calendar() -> Callable[[date], tuple[bool | None, str]]:
    """Trading day from config/market_calendar.json (jobs's ExchangeCalendar). Returns (answer, note);
    an unreadable or unverified calendar answers None so the check fails closed instead of reading N/A."""
    from ideas.ideas import ban_gate
    return ban_gate.trading_day


def build_router(store: ban_mod.BanListStore, *, events_config: Callable[[], dict] = _events_config,
                 calendar: Callable[[date], tuple[bool | None, str]] | None = None,
                 today: Callable[[], date] = ban_mod.ist_today,
                 now: Callable[[], datetime] = lambda: datetime.now(timezone.utc), http=None) -> APIRouter:
    router = APIRouter()
    calendar = calendar or _calendar()
    lock = asyncio.Lock()

    def cfg() -> tuple[dict, dict]:
        config = events_config() or {}
        return config, (config.get("sources") or {}).get("nse_fo_ban") or {}

    def state() -> dict:
        _, ban_cfg = cfg()
        day = today()
        trading, note = calendar(day)
        return ban_mod.ban_state(store, today=day, trading_day=trading, calendar_note=note,
                                 evening_cutoff=str(ban_cfg.get("evening_cutoff_ist") or "16:00"),
                                 source_url=str(ban_cfg.get("url") or ""),
                                 retry_gap_seconds=float(ban_cfg.get("retry_min_gap_seconds", 60)), now=now(),
                                 calendar=calendar)

    router.ban_state = state   # T-2509: the operations board header reads the same state (one rule)

    @router.get("/api/orchestrator/ban-list/state")
    async def ban_list_state():
        return await asyncio.to_thread(state)

    @router.post("/api/orchestrator/ban-list/fetch")
    async def ban_list_fetch():
        if lock.locked():
            raise HTTPException(409, "An NSE fetch is already running; wait for it to finish.")
        async with lock:
            config, ban_cfg = cfg()
            if not ban_cfg.get("enabled"):
                raise HTTPException(409, "nse_fo_ban is disabled in market_events.yaml; paste the list instead.")
            gap = float(ban_cfg.get("retry_min_gap_seconds", 60))
            last = await asyncio.to_thread(store.last_attempt_at)
            if last is not None:
                wait = gap - (now() - last).total_seconds()
                if wait > 0:
                    raise HTTPException(429, f"The last NSE attempt was under {int(gap)} s ago; retry in {int(wait) + 1} s "
                                             "(one request at a time keeps NSE from blocking this machine).")
            attempt = await asyncio.to_thread(ban_mod.fetch_now, store, config, trigger="RETRY", http=http, now=now)
            _log.log(logging.INFO if attempt["status"] == "OK" else logging.WARNING, "ban_list_retry_fetch",
                     extra={"log_event": "ban_list_retry_fetch",
                            "log_fields": {"status": attempt["status"], "error": attempt.get("error"),
                                              "file_trade_date": attempt.get("file_trade_date"), "count": attempt.get("count")}})
            return {"attempt": attempt, "state": await asyncio.to_thread(state)}

    @router.post("/api/orchestrator/ban-list/attempts")
    async def ban_list_attempt(body: dict):
        try:
            trigger = str(body.get("trigger") or "").upper()
            if trigger not in TIMER_TRIGGERS:
                raise ValueError(f"trigger must be one of {', '.join(TIMER_TRIGGERS)}")
            row = await asyncio.to_thread(
                store.record_attempt, attempted_at=str(body.get("attempted_at") or now().isoformat()), trigger=trigger,
                status=str(body.get("status") or "").upper(), error=body.get("error"),
                file_trade_date=body.get("file_trade_date"), symbols=body.get("symbols"),
                source_url=body.get("source_url"), fetched_at=body.get("fetched_at"))
        except (ValueError, TypeError) as exc:
            raise HTTPException(422, f"Invalid ban-list attempt: {exc}") from exc
        return {"recorded": row}

    @router.post("/api/orchestrator/ban-list/mwpl")
    async def ban_list_mwpl(body: dict):
        """T-2284: replace the MWPL levels of one NSE trade date (same service-token guard as POST /ban-list)."""
        try:
            as_of = date.fromisoformat(str(body.get("as_of") or ""))
            if as_of > today():
                raise ValueError(f"as_of {as_of.isoformat()} is after today ({today().isoformat()})")
            rows = ban_mod.normalise_mwpl_rows(body.get("rows"))
            source_url = str(body.get("source_url") or "")[:300] or None
            fetched_at = body.get("fetched_at") or now().isoformat()
            datetime.fromisoformat(str(fetched_at))
        except (ValueError, TypeError) as exc:
            raise HTTPException(422, f"Invalid MWPL levels: {exc}") from exc
        stored = await asyncio.to_thread(store.set_mwpl_levels, as_of, rows, source_url=source_url,
                                         fetched_at=str(fetched_at))
        return {"stored": stored, "as_of": as_of.isoformat()}

    @router.get("/api/orchestrator/ban-list/mwpl")
    async def ban_list_mwpl_summary():
        return await asyncio.to_thread(store.mwpl_summary)

    return router

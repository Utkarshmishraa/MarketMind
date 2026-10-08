"""T-396: F&O ban-list state for the Session page, the "Retry NSE fetch" button and the attempt ledger.

GET  /api/orchestrator/ban-list/state     today's list (source, the file's trade date, fetched_at, count, names), the
                                          attempts that concern it (each with its error) and the check: PASS / FAIL /
                                          N/A. Fails CLOSED: no list for today on a (possibly) trading day is FAIL.
POST /api/orchestrator/ban-list/fetch     one polite fetch of NSE fo_secban.csv now (one request, slot timeout),
                                          refused within `retry_min_gap_seconds` of the last attempt and while one runs.
POST /api/orchestrator/ban-list/attempts  the timer / nightly job records its attempt (OK or FAILED with the error).

All writes sit behind the app-wide cross-site guard (market_observability.web_guard). Nothing here touches a broker.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import date, datetime, timezone
from typing import Callable

from fastapi import APIRouter, HTTPException

from orchestrator import ban_list as ban_mod

_log = logging.getLogger(__name__)
TIMER_TRIGGERS = ("TIMER", "BATCH")   # RETRY is recorded only by POST /fetch itself


def _events_config() -> dict:
    from market_events.store import load_config
    try:
        return load_config()
    except (OSError, ValueError):
        return {}


def _calendar() -> Callable[[date], tuple[bool | None, str]]:
    """Trading day from config/market_calendar.json (batch_scheduler's ExchangeCalendar). Returns (answer, note);
    an unreadable or unverified calendar answers None so the check fails closed instead of reading N/A."""
    def answer(day: date) -> tuple[bool | None, str]:
        try:
            from batch_scheduler.jobs import ExchangeCalendar, load_settings
            calendar = ExchangeCalendar(load_settings().calendar_file)
            if not calendar.verified(day):
                return None, f"not verified for {day.year}"
            return bool(calendar.is_trading_day(day)), ""
        except Exception as exc:  # noqa: BLE001
            return None, f"unreadable ({type(exc).__name__})"
    return answer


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
                                 retry_gap_seconds=float(ban_cfg.get("retry_min_gap_seconds", 60)), now=now())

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
                     extra={"athena_event": "ban_list_retry_fetch",
                            "athena_fields": {"status": attempt["status"], "error": attempt.get("error"),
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

    return router

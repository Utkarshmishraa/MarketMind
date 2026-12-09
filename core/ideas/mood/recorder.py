"""The mood recorder: a supervised worker in the ideas process (api.py lifespan, switch MOOD_RECORDER_ENABLED).

Every ``serve.check_seconds`` it
1. stores the mood of every index at each fixed read point of a verified trading day (config/mood.yaml
   record.read_points, resolved through shared.session), within ``grace_minutes`` after the point; a point missed by
   more than that (the service was down) stays empty, never back-dated;
2. off-market only: fills what followed (the session's close from the stored day bars, after
   shared.session.day_close_settled_at) and each recorded news event's same-day and next-day move;
3. the next session's first hour: the index level read at open + next_hour_minutes (within the grace);
4. just before the open: today's GIFT NIFTY estimate is read and held for the overnight cue (T-3879).
A row still open after ``record.give_up_sessions`` sessions is no longer read (it stays without an outcome).
Every SQLite read and write runs in a worker thread (asyncio.to_thread), never on the event loop the alert workers share.
A mood.yaml that cannot be read turns the mood off with one plain log line; the ideas service is untouched.
Never a gate: it only writes the record.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import date, datetime, timedelta

import shared.session
from ideas import clock as clk
from ideas.clock import IST
from ideas.mood import config as mood_config
from ideas.mood import record as rec

_log = logging.getLogger(__name__)
ENABLED_ENV = "MOOD_RECORDER_ENABLED"
CONFIG_RETRY_SECONDS = 900   # technical: an unreadable mood.yaml is looked at again after this long


def enabled() -> bool:
    import os
    return os.getenv(ENABLED_ENV, "true").strip().lower() in {"1", "true", "yes"}


def _key(symbol: str) -> str:
    from shared.contracts.kite_names import INDEX_DAILY_KEYS
    return INDEX_DAILY_KEYS.get(symbol, symbol)


def give_up_day(service, now: datetime, sched=None) -> str:
    """The oldest session whose open rows are still read (record.give_up_sessions sessions back)."""
    keep = int(service.cfg["record"].get("give_up_sessions", 5))
    return shared.session.oldest_kept_session(now.astimezone(IST).date(), keep, schedule=sched).isoformat()


async def store_reads(service, now: datetime, sched) -> list[str]:
    from ideas.mood.service import index_roots
    day = now.astimezone(IST).date()
    if sched.is_trading_day(day) is not True:
        return []
    grace = timedelta(minutes=float(service.cfg["record"]["grace_minutes"]))
    stored = []
    for point, at in mood_config.read_points(service.cfg, day, sched):
        if not (at <= now < at + grace):
            continue
        for root in index_roots():
            if await asyncio.to_thread(service.store.has_read, day.isoformat(), point, root):
                continue
            mood = await service.index_mood(root)
            if mood.get("market_closed") or not isinstance(mood.get("spot"), (int, float)):
                continue
            await asyncio.to_thread(service.store.put_read, day=day.isoformat(), point=point, symbol=root,
                                    basis=rec.LIVE, read_at=now.isoformat(), mood=mood, spot=float(mood["spot"]))
            stored.append(f"{root}@{point}")
    return stored


def fill_closes(service, now: datetime, sched=None) -> int:
    """Sync (worker thread). The close of each open read from the stored day bars, once the close has settled."""
    done = 0
    for row in service.store.open_outcomes("close", give_up_day(service, now, sched)):
        day = date.fromisoformat(row["day"])
        if now < shared.session.day_close_settled_at(day):
            continue
        close = dict(service.inputs.daily_closes(_key(row["symbol"]))).get(row["day"])
        if close:
            done += service.store.set_close(row["day"], row["symbol"], close)
    return done


async def fill_next_hours(service, now: datetime, sched) -> int:
    grace = timedelta(minutes=float(service.cfg["record"]["grace_minutes"]))
    minutes = float(service.cfg["record"]["next_hour_minutes"])
    rows = await asyncio.to_thread(service.store.open_outcomes, "next", give_up_day(service, now, sched))
    done, indices = 0, None
    for row in rows:
        nxt = shared.session.next_session(date.fromisoformat(row["day"]), schedule=sched)
        opened = shared.session.session_open_at(nxt, "CM_CAS", sched)
        if opened is None:
            continue
        at = opened + timedelta(minutes=minutes)
        if not (at <= now < at + grace):
            continue
        indices = indices if indices is not None else (await service._indices())
        level = next((r.get("last") for r in indices.get("indices") or []
                      if isinstance(r, dict) and r.get("symbol") == row["symbol"]), None)
        if isinstance(level, (int, float)) and level > 0:
            done += await asyncio.to_thread(service.store.set_next_hour, row["day"], row["symbol"], nxt.isoformat(),
                                            float(level))
    return done


def news_moves(closes: dict[str, float], day: str, sched=None) -> tuple[float | None, float | None]:
    """(same-day move %, next-day move %) of a stored event day from the day closes; None where a close is missing."""
    d = date.fromisoformat(day)
    prev = shared.session.previous_session(d, schedule=sched).isoformat()
    nxt = shared.session.next_session(d, schedule=sched).isoformat()
    c0, c1, c2 = closes.get(prev), closes.get(day), closes.get(nxt)
    same = round((c1 / c0 - 1) * 100, 3) if c0 and c1 else None
    after = round((c2 / c1 - 1) * 100, 3) if c1 and c2 else None
    return same, after


def fill_news(service, now: datetime, sched=None) -> int:
    """Sync (worker thread). Each open news event's same-day and next-day move from the stored day closes."""
    done = 0
    seen: dict[str, dict] = {}
    for row in service.store.news_open(give_up_day(service, now, sched)):
        closes = seen.setdefault(row["symbol"], dict(service.inputs.daily_closes(_key(row["symbol"]))))
        same, after = news_moves(closes, row["day"], sched)
        if same is not None:
            service.store.set_news_moves(row["day"], row["symbol"], same, after)
            done += 1
    return done


async def keep_pre_open_gift(service, now: datetime, sched) -> None:
    """T-3879: market-data's one GIFT NIFTY estimate turns to the next session at the open, so today's has to be held
    before it. The service held it only when a page happened to read the mood before the open; this pass reads it in the
    last ``record.grace_minutes`` before the open, so the overnight cue counts with no page open."""
    day = now.astimezone(IST).date()
    if sched.is_trading_day(day) is not True:
        return
    opened = shared.session.session_open_at(day, "CM_CAS", sched)
    if opened is None or not (opened - timedelta(minutes=float(service.cfg["record"]["grace_minutes"])) <= now < opened):
        return
    await service.keep_gift(day.isoformat())


async def record_once(service, now: datetime | None = None, schedule=None) -> dict:
    from ideas import market_context as mc
    now = now or clk.now()
    sched = schedule or shared.session.load()
    await keep_pre_open_gift(service, now, sched)
    out = {"stored": await store_reads(service, now, sched), "closes": 0, "news": 0,
           "next_hours": await fill_next_hours(service, now, sched)}
    if not mc.in_session(now, sched):   # the day-bar reads of the outcomes never run in session
        out["closes"] = await asyncio.to_thread(fill_closes, service, now, sched)
        out["news"] = await asyncio.to_thread(fill_news, service, now, sched)
    return out


async def worker(service_factory, sleep=None) -> None:
    """Supervised loop (api.py): one pass every serve.check_seconds; a failed pass is logged, never stops the loop.
    The service is made inside the guard: an unreadable mood.yaml is one plain log line and a long wait, no restart loop."""
    sleep = sleep or clk.sleep
    said = False
    while True:
        wait = CONFIG_RETRY_SECONDS
        try:
            svc = service_factory()
            wait = float(svc.cfg["serve"]["check_seconds"])
            said = False
            await record_once(svc)
        except mood_config.MoodConfigError as exc:
            if not said:
                _log.warning(f"Market mood is off: its settings could not be read ({exc})")
                said = True
        except Exception:  # noqa: BLE001
            _log.warning("mood_record_pass_failed", exc_info=True)
        await sleep(wait)

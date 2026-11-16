"""The mood recorder: a supervised worker in the ideas process (api.py lifespan, switch MOOD_RECORDER_ENABLED).

Every ``serve.check_seconds`` it
1. stores the mood of every index at each fixed read point of a verified trading day (config/mood.yaml
   record.read_points, resolved through shared.session), within ``grace_minutes`` after the point; a point missed by
   more than that (the service was down) stays empty, never back-dated;
2. fills what followed: the session's close from the stored day bars (after shared.session.day_close_settled_at), and
   the next session's first hour from the index level read at open + next_hour_minutes (within the grace);
3. fills each recorded news event's same-day and next-day move of its stock (or the index) from the stored day bars.
Off-market and on an unverified day nothing is read (no market-data call). Never a gate: it only writes the record.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta

import shared.session
from ideas import clock as clk
from ideas.clock import IST
from ideas.mood import config as mood_config
from ideas.mood import record as rec

_log = logging.getLogger(__name__)
ENABLED_ENV = "MOOD_RECORDER_ENABLED"


def enabled() -> bool:
    import os
    return os.getenv(ENABLED_ENV, "true").strip().lower() in {"1", "true", "yes"}


def _closes(service, key: str) -> dict[str, float]:
    return dict(service.inputs.daily_closes(key))


def _key(symbol: str) -> str:
    from shared.contracts.kite_names import INDEX_DAILY_KEYS
    return INDEX_DAILY_KEYS.get(symbol, symbol)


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
            if service.store.has_read(day.isoformat(), point, root):
                continue
            mood = await service.index_mood(root)
            if mood.get("market_closed") or not isinstance(mood.get("spot"), (int, float)):
                continue
            service.store.put_read(day=day.isoformat(), point=point, symbol=root, basis=rec.LIVE,
                                   read_at=now.isoformat(), mood=mood, spot=float(mood["spot"]))
            stored.append(f"{root}@{point}")
    return stored


def fill_closes(service, now: datetime) -> int:
    done = 0
    for row in service.store.open_outcomes("close"):
        day = datetime.fromisoformat(row["day"]).date()
        if now < shared.session.day_close_settled_at(day):
            continue
        close = _closes(service, _key(row["symbol"])).get(row["day"])
        if close:
            done += service.store.set_close(row["day"], row["symbol"], close)
    return done


async def fill_next_hours(service, now: datetime, sched) -> int:
    grace = timedelta(minutes=float(service.cfg["record"]["grace_minutes"]))
    minutes = float(service.cfg["record"]["next_hour_minutes"])
    done = 0
    rows = service.store.open_outcomes("next")
    if not rows:
        return 0
    indices = None
    for row in rows:
        day = datetime.fromisoformat(row["day"]).date()
        nxt = shared.session.next_session(day, schedule=sched)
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
            done += service.store.set_next_hour(row["day"], row["symbol"], nxt.isoformat(), float(level))
    return done


def news_moves(closes: dict[str, float], day: str, sched=None) -> tuple[float | None, float | None]:
    """(same-day move %, next-day move %) of a stored event day from the day closes; None where a close is missing."""
    d = datetime.fromisoformat(day).date()
    prev = shared.session.previous_session(d, schedule=sched).isoformat()
    nxt = shared.session.next_session(d, schedule=sched).isoformat()
    c0, c1, c2 = closes.get(prev), closes.get(day), closes.get(nxt)
    same = round((c1 / c0 - 1) * 100, 3) if c0 and c1 else None
    after = round((c2 / c1 - 1) * 100, 3) if c1 and c2 else None
    return same, after


def fill_news(service, sched=None) -> int:
    done = 0
    seen: dict[str, dict] = {}
    for row in service.store.news_open():
        closes = seen.setdefault(row["symbol"], _closes(service, _key(row["symbol"])))
        same, after = news_moves(closes, row["day"], sched)
        if same is not None:
            service.store.set_news_moves(row["day"], row["symbol"], same, after)
            done += 1
    return done


async def record_once(service, now: datetime | None = None, schedule=None) -> dict:
    now = now or clk.now()
    sched = schedule or shared.session.load()
    stored = await store_reads(service, now, sched)
    return {"stored": stored, "closes": fill_closes(service, now), "next_hours": await fill_next_hours(service, now, sched),
            "news": fill_news(service, sched)}


async def worker(service_factory, sleep=None) -> None:
    """Supervised loop (api.py): one pass every serve.check_seconds; a failed pass is logged, never stops the loop."""
    sleep = sleep or clk.sleep
    while True:
        svc = service_factory()
        try:
            await record_once(svc)
        except Exception:  # noqa: BLE001
            _log.warning("mood_record_pass_failed", exc_info=True)
        await sleep(float(svc.cfg["serve"]["check_seconds"]))

"""T-3750 slice 1: the briefs' store, their worker and GET /api/ideas/brief?kind=premarket|aftermarket.

The pre-market brief is built from the pre-market plan's read and STORED once per session, before the first candle opens (so
the morning's text can never be rewritten by the day's prices); the close judges each of its level lines against the stored
day candle once that candle has settled (shared.session.day_close_settled_at) and keeps the verdicts. The after-close brief is
built from the plan's evening recap and that judgement. EXPERIMENTAL: no line has a measured record yet beyond the count of
levels reached; the brief says so. Reads only: no Kite call, no write in a GET (the worker writes), information only.

Tables ``market_briefs`` in the ideas trading database, made once at startup (``BriefStore.ensure``), reached through
``Repository.connect()`` only.
"""
from __future__ import annotations

import asyncio
import json
import logging
from datetime import date, datetime
from typing import Awaitable, Callable

from fastapi import APIRouter, HTTPException, Query

import shared.session
from ideas import brief as B
from ideas import clock as clk

_log = logging.getLogger(__name__)
PASS_SECONDS = 300   # technical: how often the worker looks (store before the open, score once the day candle has settled)
NOT_YET = "The after-close brief appears once the market has closed."
NONE_STORED = "No pre-market brief was stored for this session; the lines below are built from the plan as it is now."

TABLE = """CREATE TABLE IF NOT EXISTS market_briefs (
    id TEXT PRIMARY KEY, kind TEXT NOT NULL, session TEXT NOT NULL, built_at TEXT NOT NULL, payload TEXT NOT NULL,
    scored TEXT, scored_at TEXT)"""


class BriefStore:
    def __init__(self, repo):
        self.repo = repo

    def ensure(self) -> None:
        with self.repo.connect() as c:
            c.execute(TABLE)

    def put(self, kind: str, session: str, brief: dict, built_at: datetime) -> bool:
        """Store a brief once; a second write for the same session is refused (the morning text is never rewritten)."""
        with self.repo.connect() as c:
            cur = c.execute("INSERT OR IGNORE INTO market_briefs (id, kind, session, built_at, payload) VALUES (?,?,?,?,?)",
                            (f"{kind}:{session}", kind, session, built_at.isoformat(), json.dumps(brief, sort_keys=True, allow_nan=False)))
            return bool(cur.rowcount)

    def get(self, kind: str, session: str) -> dict | None:
        with self.repo.connect() as c:
            row = c.execute("SELECT session, built_at, payload, scored, scored_at FROM market_briefs WHERE id = ?",
                            (f"{kind}:{session}",)).fetchone()
        return _row(row)

    def latest(self, kind: str) -> dict | None:
        with self.repo.connect() as c:
            row = c.execute("SELECT session, built_at, payload, scored, scored_at FROM market_briefs WHERE kind = ? "
                            "ORDER BY session DESC LIMIT 1", (kind,)).fetchone()
        return _row(row)

    def unscored(self, kind: str) -> list[dict]:
        with self.repo.connect() as c:
            rows = c.execute("SELECT session, built_at, payload, scored, scored_at FROM market_briefs WHERE kind = ? AND scored IS NULL "
                             "ORDER BY session", (kind,)).fetchall()
        return [_row(r) for r in rows]

    def set_scored(self, kind: str, session: str, scores: dict, at: datetime) -> None:
        with self.repo.connect() as c:
            c.execute("UPDATE market_briefs SET scored = ?, scored_at = ? WHERE id = ? AND scored IS NULL",
                      (json.dumps(scores, sort_keys=True), at.isoformat(), f"{kind}:{session}"))


def _row(row) -> dict | None:
    if not row:
        return None
    return {"session": row[0], "built_at": row[1], "brief": json.loads(row[2]),
            "scored": json.loads(row[3]) if row[3] else None, "scored_at": row[4]}


class BriefService:
    def __init__(self, store: BriefStore, plan_fn: Callable[[], Awaitable[dict]], daily_fn: Callable[[str], list],
                 names: Callable[[], dict[str, str]], clock: Callable[[], datetime] = clk.now):
        self.store, self.plan_fn, self.daily_fn, self.names, self.clock = store, plan_fn, daily_fn, names, clock

    # -- the worker's steps -----------------------------------------------------------------------------------------------
    async def store_premarket(self, now: datetime) -> bool:
        """Store today's pre-market brief when the plan holds it and no candle has opened yet. False otherwise."""
        today = now.astimezone(clk.IST).date()
        sched = shared.session.load()
        opens = shared.session.session_open_at(today)
        if sched.is_trading_day(today) is not True or opens is None or now >= opens:
            return False
        if await asyncio.to_thread(self.store.get, B.PREMARKET, today.isoformat()):
            return False
        plan = await self.plan_fn()
        if str(plan.get("session")) != today.isoformat():
            return False
        lines = B.premarket_lines(plan, self.names())
        if not any(line.get("claim") for line in lines):
            return False   # no level held yet: a later pass (the plan fills in) stores it, never an empty plan
        return await asyncio.to_thread(self.store.put, B.PREMARKET, today.isoformat(), self._brief(B.PREMARKET, today.isoformat(), plan, lines, now), now)

    async def score_due(self, now: datetime) -> int:
        """Judge each stored brief of a finished session once its day candle has settled; returns the briefs scored."""
        done = 0
        for row in await asyncio.to_thread(self.store.unscored, B.PREMARKET):
            session = date.fromisoformat(row["session"])
            if now < shared.session.day_close_settled_at(session):
                continue
            ranges = await self._ranges(row["brief"]["lines"], session, now)
            scores = B.score_levels(row["brief"]["lines"], ranges)
            if scores and any(v is not None for v in scores.values()):
                await asyncio.to_thread(self.store.set_scored, B.PREMARKET, row["session"], scores, now)
                done += 1
        return done

    async def _ranges(self, lines: list[dict], session: date, now: datetime) -> dict[str, dict]:
        out = {}
        for symbol in sorted({l["claim"]["symbol"] for l in lines if l.get("claim")}):
            rng = B.day_range(await asyncio.to_thread(self.daily_fn, symbol), session)
            if rng:
                out[symbol] = {**rng, "settled": now >= shared.session.day_close_settled_at(session)}
        return out

    @staticmethod
    def _brief(kind: str, session: str, plan: dict, lines: list[dict], built_at: datetime) -> dict:
        return {"kind": kind, "title": B.TITLES[kind], "label": B.LABEL, "session": session, "as_of": plan.get("as_of"),
                "built_at": built_at.isoformat(), "lines": lines}

    async def worker(self, sleep: Callable[[float], Awaitable[None]], report: Callable[..., None] = lambda *a: None,
                     stopped: Callable[[], bool] = lambda: False) -> None:
        while not stopped():
            try:
                now = self.clock()
                await self.store_premarket(now)
                await self.score_due(now)
                report()
            except Exception as exc:   # noqa: BLE001 - one failed pass never stops the loop
                _log.warning("brief_pass_failed error=%s", type(exc).__name__)
                report(exc)
            await sleep(PASS_SECONDS)

    # -- the read -----------------------------------------------------------------------------------------------------------
    async def view(self, kind: str, now: datetime) -> dict:
        if kind not in B.KINDS:
            raise ValueError("kind must be premarket or aftermarket")
        return await (self._premarket_view(now) if kind == B.PREMARKET else self._aftermarket_view(now))

    def _wrap(self, kind: str, session: str | None, now: datetime, lines: list[dict], *, stored: bool, scores: dict | None, note: str | None,
              status: str = "OK", as_of: str | None = None) -> dict:
        today = now.astimezone(clk.IST).date().isoformat()
        shown = [{**l, "verdict": (scores or {}).get(l["id"])} for l in lines]
        return {"kind": kind, "title": B.TITLES[kind], "label": B.LABEL, "information_only": True, "status": status, "session": session,
                "last_session": bool(session and session != today), "stored": stored, "as_of": as_of or now.isoformat(),
                "lines": shown, "record": B.record_of(scores) if scores else {"judged": 0, "reached": 0, "label": B.UNSCORED},
                "note": note}

    async def _premarket_view(self, now: datetime) -> dict:
        today = now.astimezone(clk.IST).date().isoformat()
        row = await asyncio.to_thread(self.store.get, B.PREMARKET, today) or await asyncio.to_thread(self.store.latest, B.PREMARKET)
        if row:
            return self._wrap(B.PREMARKET, row["session"], now, row["brief"]["lines"], stored=True, scores=row["scored"], note=None,
                              as_of=row["brief"].get("as_of"))
        try:
            plan = await self.plan_fn()
        except Exception as exc:   # noqa: BLE001 - said in the answer
            _log.info("brief_plan_unread error=%s", type(exc).__name__)
            return self._wrap(B.PREMARKET, None, now, [], stored=False, scores=None, status="UNAVAILABLE", note="The pre-market plan could not be read.")
        lines = B.premarket_lines(plan, self.names())
        return self._wrap(B.PREMARKET, str(plan.get("session") or "") or None, now, lines, stored=False, scores=None, note=NONE_STORED,
                          as_of=plan.get("as_of"))

    async def _aftermarket_view(self, now: datetime) -> dict:
        try:
            plan = await self.plan_fn()
        except Exception as exc:   # noqa: BLE001 - said in the answer
            _log.info("brief_plan_unread error=%s", type(exc).__name__)
            return self._wrap(B.AFTERMARKET, None, now, [], stored=False, scores=None, status="UNAVAILABLE", note="The pre-market plan could not be read.")
        recap = plan.get("evening_recap") or {}
        if not recap.get("visible"):
            return self._wrap(B.AFTERMARKET, None, now, [], stored=False, scores=None, status="NOT_YET", note=NOT_YET)
        session = str(recap.get("session") or plan.get("session") or "")
        row = await asyncio.to_thread(self.store.get, B.PREMARKET, session) if session else None
        ranges = await self._ranges(row["brief"]["lines"], date.fromisoformat(session), now) if row else {}
        lines = B.aftermarket_lines(plan, row["brief"] if row else None, ranges, self.names())
        scores = {l["id"]: l["facts"].get("verdict") for l in lines if l["key"].startswith("plan:")}   # the judged plan levels
        return self._wrap(B.AFTERMARKET, session, now, lines, stored=bool(row), scores=scores,
                          note=None if row else "No pre-market brief was stored for this session, so no plan level is judged.",
                          as_of=recap.get("as_of"))


def build_router(service: BriefService) -> APIRouter:
    router = APIRouter()

    @router.get("/api/ideas/brief")
    async def brief(kind: str = Query(default=B.PREMARKET, max_length=12)):
        try:
            return await service.view(kind, clk.now())
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    return router

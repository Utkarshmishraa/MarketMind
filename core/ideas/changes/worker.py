"""The what-changed feed's pass and its supervised worker (T-3755 slice 2; switch CHANGES_WORKER_ENABLED, api.py lifespan).

One pass reads what the ideas process can already read (no Kite call, no scraping): the closed 1-minute bars of NIFTY 50
and BANK NIFTY from the signal engine, yesterday's high and low from the pre-market plan's backdrop (the stored closed
daily candle), and the verdict word of each of the owner's open positions from the trades service. The detectors
(detectors.py) turn them into candidates and ``ChangesFeed.ingest`` stores what is new. Information only: nothing here
sounds, gates, sizes or approves.

Time-aware: a pass runs only while a candle can open (shared.session ``no_bar_since`` is None); off-market the feed serves
the last session's items, labelled, and no source is asked (nothing can change). A source that fails leaves its reading out
of the pass (no item, never a guess); the failure is one plain log line. Every SQLite call runs in a worker thread.
"""
from __future__ import annotations

import asyncio
import logging
import os
from datetime import datetime
from typing import Any, Awaitable, Callable

import shared.session
from shared.contracts.kite_names import short_contract
from ideas import clock as clk
from ideas.changes import collect as C
from ideas.changes.service import ChangesFeed

_log = logging.getLogger(__name__)
ENABLED_ENV = "CHANGES_WORKER_ENABLED"
INDEX_IDS = ("NIFTY", "BANKNIFTY")   # the market tier's subjects of this slice (registry ids; the watch tier is not built yet)


def enabled() -> bool:
    return os.getenv(ENABLED_ENV, "true").strip().lower() in {"1", "true", "yes"}


class Sources:
    """What a pass reads. Each method returns None when it cannot answer (the reading is then left out)."""

    async def plan(self) -> dict | None:
        raise NotImplementedError

    async def index_bars(self, instrument_id: str, now: datetime) -> list[dict] | None:
        raise NotImplementedError

    async def positions(self) -> list[dict] | None:
        raise NotImplementedError

    async def breadth(self, instrument_id: str) -> float | None:
        """The share (0..1) of the index's companies above their day average price, or None."""
        raise NotImplementedError

    def move_threshold(self, instrument_id: str, at: datetime, cfg: dict) -> float | None:
        """The move (percent of price) that counts as following for the minutes from ``at``, or None."""
        return None


def in_session(now: datetime) -> bool:
    """True while a candle can open (the session's one rule, shared.session.no_bar_since); an unverified day is False."""
    try:
        return shared.session.no_bar_since(now) is None
    except Exception:   # noqa: BLE001 - an unreadable schedule fails closed: no pass
        return False


class ChangesWorker:
    def __init__(self, feed: ChangesFeed, sources: Sources, *, clock: Callable[[], datetime] = clk.now,
                 index_ids: tuple[str, ...] = INDEX_IDS, display_name: Callable[[str], str] | None = None):
        self.feed, self.sources, self.clock = feed, sources, clock
        self.index_ids = index_ids
        self.display_name = display_name or (lambda i: i)
        self._shares: dict[str, list[dict]] = {}   # index id -> the share above the day average price, one sample a minute
        self._states: dict[str, str] = {}   # position id -> the verdict word the last pass saw (first sight says nothing)
        self._bar_seen: dict[str, datetime] = {}   # index id -> the close time of the newest bar a pass has judged
        self._bars: dict[str, list[dict]] = {}     # index id -> the bars this pass read (grading reads them too)
        self._pruned = None                  # the IST day of the last prune
        self._lock = asyncio.Lock()         # one pass at a time (single flight)
        self.last: dict[str, Any] = {}

    async def run_pass(self) -> dict:
        async with self._lock:
            now = self.clock()
            if not in_session(now):
                self.last = {"at": now.isoformat(), "skipped": "market closed"}
                return self.last
            readings, missing = await self._readings(now)
            candidates = C.collect(readings, self.feed.cfg, now)
            stored = await asyncio.to_thread(self.feed.ingest, candidates, now) if candidates else []
            graded = await asyncio.to_thread(self.feed.grade, self._bars,
                                             lambda i, at: self.sources.move_threshold(i, at, self.feed.cfg), now)
            day = now.astimezone(clk.IST).date()
            if self._pruned != day:   # once a day: items older than feed.keep_days go (the class records keep their grades)
                await asyncio.to_thread(self.feed.store.prune, now, int(self.feed.cfg["feed"]["keep_days"]))
                self._pruned = day
            self.last = {"at": now.isoformat(), "candidates": len(candidates), "stored": len(stored), "graded": graded,
                         "missing": missing}
            return self.last

    async def _readings(self, now: datetime) -> tuple[dict, list[str]]:
        missing: list[str] = []
        readings: dict = {"indices": [], "positions": []}
        self._bars = {}
        plan = await self._safe("plan", self.sources.plan(), missing)
        backdrop = ((plan or {}).get("backdrop") or {}).get("indices") or {}
        for instrument_id in self.index_ids:
            bars = await self._safe(f"bars {instrument_id}", self.sources.index_bars(instrument_id, now), missing)
            if not bars:
                continue
            self._bars[instrument_id] = bars
            levels = C.index_levels(backdrop.get(instrument_id))
            if levels:
                for upto in self._new_bars(instrument_id, bars):
                    readings["indices"].append({"subject": {"name": self.display_name(instrument_id), "root": instrument_id},
                                                "tier": "market", "bars": bars[:upto], "levels": levels})
            self._bar_seen[instrument_id] = bars[-1]["t"]
        readings["breadth"] = []
        for instrument_id in self.index_ids:
            share = await self._safe(f"breadth {instrument_id}", self.sources.breadth(instrument_id), missing)
            samples = self._sample(instrument_id, share, now)
            if samples:
                readings["breadth"].append({"subject": {"name": self.display_name(instrument_id), "root": instrument_id},
                                            "tier": "market", "shares": samples})
        rows = await self._safe("positions", self.sources.positions(), missing)
        for row in rows or []:
            pid, name, word = str(row.get("id") or ""), row.get("name"), C.position_state_word(row.get("action"))
            if not pid or not name or word is None:
                continue
            # T-4309 item 3: the one contract style on every page ('NIFTY Nov 25400 Call', not Kite's 'NIFTY NOV 25400 CE')
            readings["positions"].append({"subject": {"name": short_contract(name), "position_id": pid},
                                          "before": self._states.get(pid), "now": word})
            self._states[pid] = word
        if rows is not None:   # a leg that left the open list is forgotten, so a re-opened one starts fresh
            open_ids = {str(r.get("id")) for r in rows}
            self._states = {k: v for k, v in self._states.items() if k in open_ids}
        return readings, missing

    def _new_bars(self, instrument_id: str, bars: list[dict]) -> range:
        """The bars a pass has not judged yet, as the lengths of the prefixes to judge (a level break is judged on each new
        closed bar, so a pass that came a minute late still sees the bar that crossed). The first pass of a run judges only
        the newest bar: a restart never replays the morning's breaks as news."""
        seen = self._bar_seen.get(instrument_id)
        if seen is None:
            return range(len(bars), len(bars) + 1) if len(bars) >= 2 else range(0)
        fresh = [i for i, b in enumerate(bars, start=1) if b["t"] > seen]
        return range(max(fresh[0], 2), fresh[-1] + 1) if fresh else range(0)

    def _sample(self, instrument_id: str, share: float | None, now: datetime) -> list[dict]:
        """Keep one share sample per minute (the minute the pass ran in), the last few only. A pass that could not read the
        share adds nothing, so a missing minute leaves a hole and the detector (contiguous minutes only) says nothing."""
        kept = self._shares.setdefault(instrument_id, [])
        if share is None or not 0.0 <= float(share) <= 1.0:
            return kept
        minute = now.astimezone(clk.IST).replace(second=0, microsecond=0)
        if kept and kept[-1]["t"] == minute:
            kept[-1] = {"t": minute, "c": float(share)}
        else:
            kept.append({"t": minute, "c": float(share)})
        del kept[:-int(self.feed.cfg["detectors"]["breadth_turn"]["persistence_minutes"]) - 2]
        return kept

    @staticmethod
    async def _safe(what: str, awaitable: Awaitable, missing: list[str]):
        try:
            return await awaitable
        except Exception as exc:   # noqa: BLE001 - one source failing leaves its reading out of the pass
            missing.append(what)
            _log.info("changes_source_unread what=%s error=%s", what, type(exc).__name__)
            return None

    async def worker(self, sleep: Callable[[float], Awaitable[None]], report: Callable[..., None] = lambda *a: None,
                     stopped: Callable[[], bool] = lambda: False) -> None:
        """The supervised loop: one pass, then wait ``feed.pass_seconds``. ``stopped`` ends it (tests, shutdown)."""
        wait = float(self.feed.cfg["feed"]["pass_seconds"])
        while not stopped():
            try:
                await self.run_pass()
                report()
            except Exception as exc:   # noqa: BLE001 - one failed pass never stops the loop
                _log.warning("changes_pass_failed error=%s", type(exc).__name__)
                report(exc)
            await sleep(wait)


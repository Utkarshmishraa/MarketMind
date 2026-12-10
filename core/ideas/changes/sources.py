"""The real sources of a what-changed pass (T-3755 slice 2): the pre-market plan's own read (yesterday's high and low), the
signal engine's closed 1-minute bars of an index, the trades service's open positions. Reads only: no Kite call, no write,
no broker. A source that cannot answer returns None (the pass leaves that reading out)."""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Awaitable, Callable

import shared.session
from ideas import bar_source
from ideas.changes import grading
from ideas.changes.worker import Sources
from ideas.clock import IST
from ideas.loopback_url import service_client
from shared.contracts import night_results

PART_TIMEOUT_S = 3.0   # technical: one local-service read's wait


def bars_of(candles, now: datetime) -> list[dict]:
    """Engine candles (closed, 1 minute) -> detector bars; ``t`` = the minute the bar CLOSED (IST), the moment its close
    was known. Empty when the newest bar trails ``now`` by more than the session's own 'series behind' bound."""
    if not candles:
        return []
    bars = [{"t": c.close_time.astimezone(IST), "o": c.open, "h": c.high, "l": c.low, "c": c.close} for c in candles]
    if now - bars[-1]["t"] > timedelta(minutes=shared.session.INDEX_SERIES_BEHIND_MIN):
        return []
    return bars


class LiveSources(Sources):
    def __init__(self, plan_fn: Callable[[], Awaitable[dict]], tracker_url: str | None,
                 token_of: Callable[[str], int | None], engine=None,
                 mood_fn: Callable[[str], Awaitable[dict]] | None = None,
                 profile_name: Callable[[str], str | None] | None = None):
        self._plan, self._tracker, self._token_of = plan_fn, tracker_url, token_of
        self._engine, self._mood = engine, mood_fn
        self._profile_name = profile_name

    def move_threshold(self, instrument_id: str, at: datetime, cfg: dict) -> float | None:
        """From the nightly time-of-day profile of the index (stored under its spot name), None before the first run."""
        name = self._profile_name(instrument_id) if self._profile_name else None
        if not name:
            return None
        return grading.threshold(night_results.read(night_results.TIME_PROFILE), name, at, cfg)

    async def plan(self) -> dict | None:
        return await self._plan()

    async def index_bars(self, instrument_id: str, now: datetime) -> list[dict] | None:
        engine = self._engine or bar_source.default_engine()
        token = self._token_of(instrument_id)
        opens = shared.session.session_open_at(now.astimezone(IST).date())
        if engine is None or not token or opens is None:
            return None
        async with service_client(PART_TIMEOUT_S) as client:
            answer = await engine.minute_bars(client, int(token), opens)
        return bars_of(answer[0], now) if answer else None

    async def breadth(self, instrument_id: str) -> float | None:
        """The index mood's own breadth part (the ideas mood service, a kept read): the share of the index's companies above
        their day average price. None when the part is missing or has no such share."""
        if self._mood is None:
            return None
        mood = await self._mood(instrument_id)
        part = next((p for p in (mood or {}).get("parts") or [] if p.get("key") == "breadth"), None)
        pct = ((part or {}).get("facts") or {}).get("share_above_vwap_pct")
        return float(pct) / 100.0 if isinstance(pct, (int, float)) and not isinstance(pct, bool) else None

    async def positions(self) -> list[dict] | None:
        if not self._tracker:
            return None
        async with service_client(PART_TIMEOUT_S) as client:
            response = await client.get(f"{self._tracker.rstrip('/')}/api/trades/personal/positions")
        if response.status_code != 200:
            return None
        return [{"id": i.get("id"), "name": i.get("name") or i.get("display_name"), "action": (i.get("verdict") or {}).get("action")}
                for i in response.json().get("items") or [] if isinstance(i, dict) and str(i.get("status", "OPEN")).upper() == "OPEN"]

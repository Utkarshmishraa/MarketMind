"""The collector's closed 1-minute bars of one contract, read over HTTP (GET /bars/{token}): the ONE reader of every
service that serves today's bars from the live stream instead of a Kite call (T-3051 the server chart, moved here by
T-2273 so market-data's history read uses the same reader: a service may import only its own packages + shared).

One read in flight per contract (memo ``MEMO_S``), a back-off by failures in a row and a per-token back-off for a
contract the stream does not hold. No Kite call, no sleep; the body rules are shared.contracts.engine_bars.
"""
from __future__ import annotations

import asyncio
import logging
import os
import time
from collections.abc import Callable
from datetime import datetime

import httpx

from shared.contracts.engine_bars import MinuteRow, parse_bars_body

_log = logging.getLogger(__name__)

ENGINE_URL_ENV = "SIGNAL_ENGINE_URL"
READ_TIMEOUT_S = 0.25            # a technical bound: the chart's own tail wait (chart_history_service.TAIL_WAIT_SECONDS)
MEMO_S = 1.0                     # a page's reads of one contract share one collector read; a closed minute moves once a minute
MEMO_TOKENS = 256                # technical bound of the memo
UNKNOWN_TOKEN_BACKOFF_S = 60.0   # not on the stream: not asked again for this long (a lease starts within a pass)
DOWN_BACKOFF_S = (5.0, 20.0, 80.0, 300.0)   # by failures in a row, as ideas.bar_source (T-3024). A load control, UNCALIBRATED


class StreamReader:
    """Reads the collector's closed minutes of one contract, with one read in flight per contract and a back-off."""

    def __init__(self, base: str | None = None, client=None, clock: Callable[[], float] = time.monotonic) -> None:
        self._base, self._client, self._clock = base, client, clock
        self._memo: dict[int, tuple[datetime, float, asyncio.Future]] = {}
        self._unknown: dict[int, float] = {}
        self._down_until = 0.0
        self._failures = 0
        self.counters = {"reads": 0, "unknown": 0, "failed": 0, "retried": 0}

    def base(self) -> str:
        return (self._base if self._base is not None else os.getenv(ENGINE_URL_ENV) or "").rstrip("/")

    def enabled(self) -> bool:
        return bool(self.base())

    def _failed(self, why: str) -> None:
        if self._clock() < self._down_until:
            return    # reads in flight when the first one failed are the same incident
        wait = DOWN_BACKOFF_S[min(self._failures, len(DOWN_BACKOFF_S) - 1)]
        self._failures += 1
        self._down_until = self._clock() + wait
        self.counters["failed"] += 1
        _log.info("chart_stream_unavailable reason=%s retry_s=%.0f", why, wait)

    async def _get(self, token: int, since: datetime):
        if self._client is None:
            self._client = httpx.AsyncClient(timeout=READ_TIMEOUT_S)
        url, params = f"{self.base()}/bars/{int(token)}", {"since": since.isoformat(), "leased": "true"}
        try:
            return await self._client.get(url, params=params, timeout=READ_TIMEOUT_S)
        except httpx.RemoteProtocolError:   # a reused keep-alive connection the peer just closed: a read, asked once more
            self.counters["retried"] += 1
            return await self._client.get(url, params=params, timeout=READ_TIMEOUT_S)

    async def _read(self, token: int, since: datetime) -> tuple[list[MinuteRow], datetime | None, datetime] | None:
        self.counters["reads"] += 1
        try:
            response = await self._get(token, since)
        except (httpx.HTTPError, OSError, asyncio.TimeoutError) as exc:
            self._failed(type(exc).__name__)
            return None
        status = getattr(response, "status_code", 0)
        try:
            body = response.json()
        except ValueError:
            body = None
        if status == 404 and isinstance(body, dict) and body.get("error") == "UNKNOWN_TOKEN":
            self._failures = 0
            self.counters["unknown"] += 1
            self._unknown[token] = self._clock() + UNKNOWN_TOKEN_BACKOFF_S
            return None
        parsed = parse_bars_body(body) if status == 200 else None
        if parsed is None:
            self._failed(f"HTTP {status}" if status != 200 else "malformed")
            return None
        self._failures = 0
        return parsed

    async def minutes(self, token: int, since: datetime) -> tuple[list[MinuteRow], datetime | None, datetime] | None:
        """(closed minutes from ``since``, covers_from, complete_through), or None when the stream cannot answer."""
        now = self._clock()
        if now < self._down_until or self._unknown.get(token, 0.0) > now:
            return None
        held = self._memo.get(token)
        if held is None or held[0] != since or now - held[1] >= MEMO_S:
            if len(self._memo) >= MEMO_TOKENS:
                self._memo = {k: v for k, v in self._memo.items() if not v[2].done()}
            held = (since, now, asyncio.ensure_future(self._read(token, since)))
            self._memo[token] = held
        return await asyncio.shield(held[2])

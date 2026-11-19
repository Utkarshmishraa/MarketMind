"""T-3867: on start, ideas waits (bounded) for the services it reads before its first passes.

Live 17 Nov 2026 (in-session deploys 11:03, 11:45, 12:35): the restarted ideas service started its loops at once. For
6-19 s every connection to market data timed out (market data itself was up: "Ready" before, no restart), so the first
option-lane close failed ("Insight catalogue network failure (ConnectTimeout)": the 12:35 close never judged) and about
15 warnings followed (quote batch, candles, pre-market plan, risk budget, news in play, system status). Now the loops
that read another service (the idea worker with its lane and Desk passes, the start-up warm, the context, contract and
capital loops) start only once each source named here ANSWERS, or after ``bound_s``, whichever comes first. A source
answers when it returns any HTTP answer (a refusal is still an answer: the network works); a timeout or refused
connection is not. One plain line says it waits, one says when the sources answer; a source that never answered within
the bound is one warning and the loops start anyway (their reads fail and are retried as they always are).

The sources are ideas' own start dependencies (deploy/docker/compose.yaml ``depends_on``: market data and the broker).
Trades is not waited for: it starts after ideas (it depends on ideas being healthy), so waiting for it would hold both.
Liveness says ``starting`` (503) while the wait runs and readiness names the sources still waited for: honest, not a
failure. Decision support only: nothing here decides, approves or places anything.
"""
from __future__ import annotations

import asyncio
import logging
import time
from typing import Awaitable, Callable

_log = logging.getLogger(__name__)   # routed to the central Operations collector by shared.observability
# technical bounds, no trading value: one probe's own bound and the pause between probes of a source not answering yet
TRY_S = 1.0
EVERY_S = 0.5
# T-4074 (live 19 Nov 22:14-22:32, every market-data restart): /health answered in 0.1 s while market data's first real
# reads took 2-10 s (its history store prepared itself behind them), so the passes started at once and their reads
# timed out. Market data is now asked for a real read, the index list (the first read ideas' own passes make, through
# the history store), and given READ_TRY_S for it; a refusal is still an answer. Technical bounds, no trading value.
MARKET_READ_PATH = "/api/market/indices"
READ_TRY_S = 8.0

Probe = Callable[[str], Awaitable[bool]]   # url -> True when the source gave any HTTP answer


def try_s(url: str) -> float:
    """One probe's own bound: a real read gets READ_TRY_S, a liveness read TRY_S."""
    return READ_TRY_S if url.endswith(MARKET_READ_PATH) else TRY_S


def sources_of(config) -> tuple[tuple[str, str], ...]:
    """(name, url) of ideas' start dependencies, by the same URL rules as its /health probes: market data
    (INSIGHT_DATA_BASE_URL, a real read: its index list, T-4074) and the broker (SERVER_INTERNAL_URL, its liveness)."""
    import os
    from ideas.loopback_url import require_loopback
    from ideas.market_client import INSIGHT_DATA_DEFAULT
    market = getattr(config, "insight_data_url", None) or INSIGHT_DATA_DEFAULT
    broker = require_loopback(getattr(config, "server_api_url", None) or os.getenv("SERVER_INTERNAL_URL"),
                              "http://127.0.0.1:8000", "SERVER_INTERNAL_URL")
    return (("market data", f"{market.rstrip('/')}{MARKET_READ_PATH}"), ("the broker", f"{broker.rstrip('/')}/health/live"))


def _names(names: list[str]) -> str:
    if len(names) <= 1:
        return "".join(names)
    return ", ".join(names[:-1]) + " and " + names[-1]


class SourcesGate:
    """Wait once, bounded, for every (name, url) of ``sources`` to answer ``probe``. ``on`` False: nothing is waited
    for (unit tests, a service run without its loops)."""

    def __init__(self, sources: tuple[tuple[str, str], ...], bound_s: float, probe: Probe, *, on: bool = True,
                 monotonic: Callable[[], float] = time.monotonic,
                 sleep: Callable[[float], Awaitable[object]] | None = None) -> None:
        self.sources, self.bound_s, self.probe, self.on = tuple(sources), float(bound_s), probe, on
        self.monotonic = monotonic
        self.sleep = sleep or asyncio.sleep
        self.started_at: float | None = None
        self.finished_at: float | None = None
        self.answered: dict[str, float] = {}   # name -> seconds after the start it first answered
        self._said = False

    async def _answers(self, url: str) -> bool:
        try:
            return bool(await asyncio.wait_for(self.probe(url), try_s(url) + 0.5))
        except Exception:   # noqa: BLE001 - not answering yet (a timeout, a refused connection): asked again
            return False

    async def _wait_one(self, name: str, url: str) -> None:
        while not await self._answers(url):   # bounded: gives up once bound_s has passed
            if not self._said:   # the first source that did not answer: the one waiting line
                self._said = True
                _log.info("Waiting for %s to answer before the first passes (at most %g s)",
                          _names([n for n, _ in self.sources]), self.bound_s)
            if self.monotonic() - (self.started_at or 0.0) >= self.bound_s:
                return
            await self.sleep(EVERY_S)
        self.answered[name] = round(self.monotonic() - (self.started_at or 0.0), 1)

    async def wait(self) -> None:
        """Wait until every source answered or ``bound_s`` passed; the lines are said once each."""
        if not self.on or self.started_at is not None:
            return
        self.started_at = self.monotonic()
        names = [name for name, _ in self.sources]
        await asyncio.gather(*(self._wait_one(name, url) for name, url in self.sources))
        self.finished_at = self.monotonic()
        took = round(self.finished_at - self.started_at, 1)
        missing = [name for name in names if name not in self.answered]
        if missing:
            _log.warning("Starting the passes without %s: no answer within %g s; their reads fail and are tried again "
                         "as usual", _names(missing), self.bound_s)
        else:
            _log.info("%s answer%s after %g s: the passes start", _names(names).capitalize(),
                      "s" if len(names) == 1 else "", took)

    def waiting(self) -> bool:
        """True while the wait runs (liveness then says starting)."""
        return self.on and self.started_at is not None and self.finished_at is None

    def settled(self) -> bool:
        """The wait is over (or off): the loops run."""
        return not self.on or self.finished_at is not None

    def snapshot(self) -> dict:
        names = [name for name, _ in self.sources]
        state = ("off" if not self.on else "not_started" if self.started_at is None else
                 "waiting" if self.finished_at is None else
                 "ready" if len(self.answered) == len(names) else "started_without")
        return {"state": state, "bound_s": self.bound_s, "answered_after_s": dict(self.answered),
                "waiting_for": [n for n in names if n not in self.answered]}

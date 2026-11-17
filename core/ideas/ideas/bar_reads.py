"""The ideas service's bar reads (IdeasService mixin, moved from ideas/service.py on 8 Nov 2026): the one history path
(``_history``, ideas.bar_source), the incremental cache reads (``_bars``, ``_prefetch``), the earlier sessions' 5-minute
bars and the day's bar cache on disk (T-1429 warm start and writes)."""
from __future__ import annotations

import asyncio
import contextvars
import logging
from collections.abc import Callable
from datetime import date, datetime, timedelta

import shared.session
from ideas import bar_source
from ideas import clock as clk
from ideas.candles import KiteHistoryError
from ideas.ideas import barcache, ports
from ideas.ideas.pacing import LimiterDeadline
from shared.session import IST
from shared.contracts.bar import Bar

_log = logging.getLogger(__name__)

FIVE_MINUTE_WINDOW_DAYS = 7    # calendar days of 5-minute bars the card context reads (five_minute_start)

# T-1429: which pass a history read belongs to (set at the start of each pass; the tasks it starts inherit it), so each
# pass reports its own history calls (the engine reader's counters are process-wide)
PASS_LANE: contextvars.ContextVar[str] = contextvars.ContextVar("ideas_pass_lane", default="other")

# T-2166: when the current task's last history read was sent (its limiter grant, service clock); None = no history read
# (an engine or sandbox answer). Set by _history's slot, read by _bars in the same task (each prefetch read is its own
# task, so concurrent reads never see each other's time)
HISTORY_SENT: contextvars.ContextVar[datetime | None] = contextvars.ContextVar("ideas_history_sent", default=None)


def five_minute_start(day: date) -> datetime:
    """Start of the 7-day 5-minute series the card context reads for ``day`` (one cached series): that day's CM_CAS open from the session schedule (shared.session.fetch_start, T-492)."""
    return shared.session.fetch_start(day - timedelta(days=FIVE_MINUTE_WINDOW_DAYS))


def to_bars(candles) -> list[Bar]:
    return [Bar(c.open_time.astimezone(IST), c.open, c.high, c.low, c.close, c.volume) for c in candles if c.is_closed]


class BarReads:
    """Needs ``limiter``, ``history_calls``, ``clock``, ``manager``, ``engine_bars``, ``cache``, ``bar_store``,
    ``tuning``, ``state`` and the day bookkeeping IdeasService.__init__ makes."""

    def _symbol_for(self, token: int) -> str:
        """The instrument's name for a log line: the catalogue's, else an index spot's (T-4065: SENSEX's token 265 was
        "symbol ?"), else "instrument <token>"."""
        name = (getattr(self, "token_names", None) or {}).get(token)
        if name is None:
            from ideas.ideas.index_targets import index_token_names
            name = index_token_names().get(int(token))
        return str(name) if name is not None else f"instrument {token}"

    async def _history(self, token: int, interval: str, start: datetime, end: datetime,
                       urgent: bool = True, deadline: float | None = None,
                       recheck: Callable[[bool], None] | None = None, close_reread: bool = False) -> list[Bar]:
        """T-1176: the one bar path (ideas.bar_source): the signal engine's completed 1m bars (resampled) when
        the engine holds the token and covers the window, else the market_data history endpoint. Only the history
        read takes a limiter slot; its typed failures (PermissionError, KiteHistoryError) are unchanged.
        T-1389: with a bars port installed (a Test-a-day sandbox run, ideas.ideas.ports) the recorded day answers
        instead, on the clock seam (no bar after the clock; nothing recorded = ports.DataGap, a KiteHistoryError).
        T-2638 ``recheck``: market_data's re-adjust read (``bar_source.insight_history``); a recorded day ignores it.
        T-3186 ``close_reread``: market_data's settled read of the newest day candles; a recorded day ignores it."""
        port = ports.bars()
        if port is not None:
            return to_bars(await port.candles(token, interval, start, end))

        async def slot() -> None:
            await self.limiter.wait(urgent, deadline)
            self.history_calls[PASS_LANE.get()] += 1
            HISTORY_SENT.set(self.clock())     # T-2166: the read goes out now (read back by _bars, same task)

        # T-1552: an option contract's read carries the switch; an underlying's call is exactly as before
        # T-2892: and the lease of a contract no pass target holds (signal router premium, option lane cap, bar views)
        option = ({"option_contract": True, "option_source": getattr(self, "option_bars", bar_source.KITE_HISTORY),
                   "lease": getattr(self, "_lease_read", None)}
                  if token in getattr(self, "_option_tokens", ()) else {})
        candles = await bar_source.read_candles(token, interval, start, end,
                                                history=bar_source.insight_history(self.manager.client, before=slot,
                                                                                  recheck=recheck,
                                                                                  close_reread=close_reread),
                                                engine=self.engine_bars, client=self.manager.client, caller="ideas",
                                                **option)
        return to_bars(candles)

    async def _bars(self, token: int, interval: str, start: datetime, now: datetime, urgent: bool = True,
                    deadline: float | None = None) -> list[Bar]:
        """Closed bars from ``start`` to ``now``: from the cache, asking Kite only for bars that can have closed since
        the last cached one (nothing at all when none can have). ADR-10: a pass no longer re-downloads a session.
        E-008: a failed Kite request raises KiteHistoryError from ``_history`` BEFORE the merge, so the cache keeps its
        bars (an empty "replace" merge would have wiped them) and the caller skips the symbol for this pass."""
        window = self.cache.fetch_window(token, interval, start, now)
        if window is not None:
            HISTORY_SENT.set(None)
            fresh = await self._history(token, interval, window[0], window[1], urgent, deadline)
            self.cache.merge(token, interval, start, fresh, replace=window[0] == start)
            # T-1976: closed bars are asked for once; T-2166: counted from when the read was sent, not the pass start
            self.cache.answered(token, interval, start, window, now, HISTORY_SENT.get())
        return self.cache.bars(token, interval, start)

    async def _warm_earlier_sessions(self, tokens: list[int], today: date, deadline: float | None,
                                     urgent: bool = False) -> None:
        """The 5-minute bars of the sessions before ``today`` for ``tokens`` that hold none: final bars, one read per
        series per day through the shared limiter, never per pass. The read ends at the previous session's close (asked
        as of today's midnight), so market-data serves it from its stored days. T-3148: an index underlying has no
        slow-lane series, so its card's trend (EMA 50, 50 bars) stayed no data until mid-afternoon on today's bars alone.
        T-3466 ``urgent``: the read of a card being saved now (idea_commit._card_reads) asks urgently; a non-urgent read
        with no deadline waited behind every urgent read of the first hour, past the card's 3 s budget."""
        start = five_minute_start(today)
        need = [t for t in tokens if (t, today) not in self._earlier_read
                and not any(b.session < today for b in self.cache.bars(t, "5m", start))]
        if need:
            midnight = datetime(today.year, today.month, today.day, tzinfo=IST)
            done = await self._prefetch([(t, "5m", start) for t in need], midnight, urgent, deadline)
            self._earlier_read.update((t, today) for t, ok in zip(need, done) if ok)

    async def _prefetch(self, requests: list[tuple[int, str, datetime]], now: datetime, urgent: bool,
                        deadline: float | None = None) -> list[bool]:
        """Fetch many (token, interval, start) series with bounded concurrency. Returns per request whether its bars
        are now in the cache; a failed or not-attempted (deadline) request is False and the pass skips that symbol.
        The shared limiter spaces every request, so this only overlaps round-trip time. A rejected Kite token aborts."""
        done = [False] * len(requests)
        gate = asyncio.Semaphore(self.tuning.concurrency)
        fatal: list[BaseException] = []

        async def one(index: int) -> None:
            token, interval, start = requests[index]
            # T-3441: at the open and when today's first bar closes, each series' Kite read waits its own fixed share of
            # a few seconds (barcache.open_stagger) BEFORE taking a concurrency slot, so the burst is spread; a series
            # with nothing to ask, and a recorded-day sandbox run, are never held
            if ports.bars() is None and self.cache.fetch_window(token, interval, start, now) is not None:
                hold = barcache.open_stagger(token, interval, now)
                if hold > 0:
                    await clk.sleep(hold)
            async with gate:
                if deadline is not None and clk.monotonic() > deadline:
                    return
                try:
                    await self._bars(token, interval, start, now, urgent, deadline)
                    done[index] = True
                except LimiterDeadline:
                    return          # not reached within the budget: first in line next pass (least recently seen)
                except PermissionError as exc:
                    fatal.append(exc)
                except KiteHistoryError as exc:   # E-008: not "no new bars"; cache kept, symbol skipped this pass
                    # T-4065: the one line of a failed read (candles.py no longer logs a strict read), named, with
                    # the cause's class (the owner line puts it in words); the token stays in the debug record
                    cause = exc.__cause__ if exc.__cause__ is not None else exc
                    _log.warning("idea_history_failed instrument=%s interval=%s error=%s", self._symbol_for(token),
                                 interval, type(cause).__name__)
                    _log.debug("idea_history_failed_detail token=%s interval=%s detail=%s", token, interval, exc)
                except Exception as exc:   # one bad symbol never stops the pass
                    _log.warning("idea_history_failed instrument=%s interval=%s error=%s", self._symbol_for(token),
                                 interval, type(exc).__name__)

        await asyncio.gather(*(one(i) for i in range(len(requests))))
        if fatal:
            raise fatal[0]
        return done

    def _reset_day(self, today: date) -> None:
        if self.cache_day != today:
            self.cache.clear()
            self._prev.clear()
            self._slow_seen.clear()
            self._equity_triggers.clear()
            self.cache_day = today

    async def _day_ready(self, today: date) -> None:
        """``_reset_day`` and, once per trading day, the T-1429 warm start: the bars this day's earlier process merged
        are put back into the cache before any pass asks Kite for anything, so a restart asks only for the bars closed
        since (the same incremental reads a warm process makes). Off in a sandbox run (bars port) and without a store.
        A file that cannot be read starts cold, exactly as before."""
        self._reset_day(today)
        if self.bar_store is None or ports.bars() is not None or self._bars_restored == today:
            return
        async with self._restore_lock:
            if self._bars_restored == today:
                return
            began = clk.monotonic()
            try:
                series = await asyncio.to_thread(self.bar_store.load, today)
            except Exception as exc:   # noqa: BLE001 - a broken file means a cold start, never a failed pass
                _log.warning("idea_bar_cache_restore_failed error=%s", type(exc).__name__)
                series = {}
            count, bars = self.cache.install(series) if self.cache_day == today else (0, 0)
            self._bars_restored = today
            self.state["bar_cache"] = {"restored_series": count, "restored_bars": bars,
                                       "restore_seconds": round(clk.monotonic() - began, 2), "written_bars": 0,
                                       "write_failures": 0}
            if count:
                _log.info("idea_bar_cache_restored series=%d bars=%d seconds=%.2f", count, bars,
                          clk.monotonic() - began)

    async def _persist_bars(self, today: date) -> None:
        """T-1429: write this pass's merges to the day's store (in a worker thread). A failed write is put back in
        front of the queue and retried with the next pass, so the file never skips a merge.
        Code review 23 Oct #5: the fast and slow passes both write; one asyncio lock spans take + write + requeue, so
        batches reach the file in the order they were taken (a later reset can never be overwritten by older bars, and a
        failed batch is back in front before the next one is taken)."""
        if self.bar_store is None or ports.bars() is not None or self.cache_day != today:
            return
        loop = asyncio.get_running_loop()
        held = getattr(self, "_bar_write_lock", None)
        if held is None or held[0] is not loop:   # one lock per event loop (tests run several loops)
            held = self._bar_write_lock = (loop, asyncio.Lock())
        async with held[1]:
            ops = self.cache.take_pending()
            if not ops:
                return
            view = self.state.setdefault("bar_cache", {"written_bars": 0, "write_failures": 0})
            try:
                written = await asyncio.to_thread(self.bar_store.write, today, ops)
                view["written_bars"] = view.get("written_bars", 0) + written
            except Exception as exc:   # noqa: BLE001 - persistence never fails a pass
                if self.cache_day == today:
                    self.cache.requeue(ops)
                view["write_failures"] = view.get("write_failures", 0) + 1
                _log.warning("idea_bar_cache_write_failed error=%s pending_ops=%d", type(exc).__name__, len(ops))

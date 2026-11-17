"""The options alert lane inside the live ideas service: one task per 1-minute close, one at a time, and the
``LaneDeps`` built from what the service already reads (types.py). The service holds one ``LiveLane`` and calls
``start(at)`` from its worker at every close (IdeasService.start_option_lane); nothing here changes another lane.

Reads: the catalogue and the bar cache (``service.catalogue`` / ``service._prefetch``: the collector's stream for every
F&O underlying, a gap one history read), the evening list (the paper-ledger file, read only), the stored day candles
(the previous session's high and low), the waiting option-quote read (liquidity.prefetch_contract_quotes: the stream
first, REST for the rest) and the My strategies rows (my_strategies.scan, unchanged). Writes: record.StoreRecorder.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import date, datetime, timedelta

import shared.session
from ideas import bar_source
from ideas import clock as clk
from ideas.clock import IST
from ideas.ideas import ban_gate, liquidity, my_strategies
from ideas.ideas.index_targets import index_targets
from ideas.ideas.option_lane import record, runner, signal_hold
from ideas.ideas.option_lane.fire import listed_roots
from ideas.ideas.option_lane.types import LaneDeps
from ideas.ideas.strategy_ideas.live import LiveStrategyIdeas
from shared.contracts.kite_names import INDEX_DAILY_KEYS, INDEX_SPOT_NAMES

_log = logging.getLogger(__name__)   # routed to the central Operations collector by shared.observability
# technical bounds, no trading value: how long the evening-list read is reused (a morning rebuild is seen within it)
# and how long one close's bar reads may take (inside the 10 s alert target)
LIST_TTL_S = 120.0
BARS_S = 4.0
# T-3701: the two confirming Desk passes a lane alert wakes are confirm_seconds (alerts.yaml lifecycle, the one place)
# plus this margin apart (a pass takes its time a moment after it starts); a regular worker pass already running is
# waited out this often, this many times (then the regular passes confirm, as before). Plumbing, no trading value
CONFIRM_MARGIN_S = 1.0
CONFIRM_BUSY_S = 2.0
CONFIRM_TRIES = 3
# review A F-12: a lane run still going this long after the close it started for is stalled (every later close is
# skipped): store.option_lane_stalled, a monitoring alert (monitor_build.monitoring_causes). Plumbing, no trading value
STALL_S = 180.0


class BarsLate(Exception):
    """T-3465: a lane row's 1-minute read was not done within BARS_S (the row waits for the next close)."""


def _configs(svc) -> tuple[dict, object, dict | None]:
    """The close's config reads (a worker thread): ideas.yaml, the setups file and, T-3588, each setup's research library
    grade (priority_list.setup_grades, the priority list's own). A grade that cannot be read is logged and every My
    strategy alert of this close says Not graded: an alert is never held for its label (owner 6 Nov: every idea notifies)."""
    from ideas.ideas import priority_list
    params, mine = svc.params(), my_strategies.load()
    try:
        grades = priority_list.setup_grades(mine)
    except Exception:  # noqa: BLE001 - labelled Not graded this close, logged; the alert itself is never held
        _log.warning("option_lane_grades_unreadable", exc_info=True)
        grades = None
    return params, mine, grades


def previous_levels(store, day: date, roots, schedule=None) -> dict[str, tuple[float, float]]:
    """{root: (high, low)} of the session before ``day`` from the stored day candles: the index rows' levels (the lane's
    triggers and, T-3287, the Desk's Watch band read the same). ``schedule``: the caller's loaded one (None: load it)."""
    prev = shared.session.previous_session(day, schedule=schedule)
    keys = {root: INDEX_DAILY_KEYS[root] for root in roots if root in INDEX_DAILY_KEYS}
    stored = store.daily_bars_since(sorted(set(keys.values())), prev)
    out = {}
    for root, key in keys.items():
        bar = next((b for b in stored.get(key) or [] if b.session == prev), None)
        if bar is not None:
            out[root] = (float(bar.high), float(bar.low))
    return out


def missing_levels(levels: dict, roots) -> list[str]:
    """T-3494 (review 13 Nov): the index roots with no previous-session high / low (no stored day bar): the lane has no
    row for them, so the Desk and the ops board say 'levels missing' instead of dropping them silently."""
    return [str(root) for root in roots if root not in levels]


class LiveLane:
    def __init__(self, service) -> None:
        self.service = service
        self.task: asyncio.Future | None = None
        self.pending: dict = {}            # trigger id -> trigger whose price read is retried on the next close
        self._list: tuple | None = None    # (day, read at, the evening list body)
        self._prev: tuple | None = None    # ((day, roots), {root: (high, low)})
        self._seen: dict = {}              # My strategies: (family, symbol) -> last candle close judged today
        self._warm: set = set()            # My strategies: (day, token) whose closed sessions' bars are held
        self._warmed_day: date | None = None
        self.followed: dict = {}           # T-3291 capture: (day, tradingsymbol) -> contract payload, taped all session
        self.tape_task: asyncio.Future | None = None
        self.strategy_ideas = LiveStrategyIdeas(service)   # T-3612: the Desk's multi-leg Strategy ideas
        self.confirms: set = set()         # T-3701: the confirm wakes still waiting (held until done)
        self.task_at: datetime | None = None   # review A F-12: the close the running task started for

    def follow(self, contracts: list[dict]) -> None:
        """T-3291 (owner 10 Nov 2026: "never miss storing those details"): remember every contract the lane picked or
        watches today; ``keep_taped`` reads them again at every close for the rest of the session."""
        day = self.service.clock().astimezone(IST).date()
        if self.followed and next(iter(self.followed))[0] != day:
            self.followed.clear()
        for payload in contracts:
            name = str((payload or {}).get("tradingsymbol") or "").upper()
            if name:
                self.followed.setdefault((day, name), payload)

    def keep_taped(self) -> asyncio.Future | None:
        """One background quote read of every followed contract (liquidity.prefetch_contract_quotes background: the
        stream's books first, one batch for the rest, never waited on; every answer is taped, quote_tape). At most
        liquidity.MAX_BATCH contracts, newest first; a read still running is left to finish."""
        if not self.followed or (self.tape_task is not None and not self.tape_task.done()):
            return None
        wanted = list(self.followed.values())[-liquidity.MAX_BATCH:]

        async def read() -> None:
            try:
                await liquidity.prefetch_contract_quotes(wanted, background=True)
            except Exception as exc:   # noqa: BLE001 - a lost tape read; the next close reads again
                _log.warning("option_lane_tape_read_failed error=%s", type(exc).__name__)
        self.tape_task = asyncio.ensure_future(read())
        return self.tape_task

    def start(self, at: datetime) -> asyncio.Future | None:
        """Run the lane for the close before ``at``; a run still going is left to finish (the next close carries on).
        A failure is logged and shown in the service state; it never stops the worker."""
        self.keep_taped()
        store = self.service.store
        if self.task is not None and not self.task.done():
            store.option_lane_stalled = (at - self.task_at).total_seconds() >= STALL_S
            return None
        store.option_lane_stalled, self.task_at = False, at

        async def run() -> None:
            try:
                deps = await self.deps()
                self.strategy_ideas.start(at, deps)   # T-3612: its own task, on its own grid closes only
                results = await runner.run_bar_close(at, deps)
                await signal_hold.refresh(at, deps, signal_hold.HOLDS)   # T-3842: each sent alert's own signal, again
                self.service.state["option_lane"] = {**runner.summary(at, results),
                                                     **await self._alert_counts(deps, at)}
                store.option_lane_failed_closes = 0
                self.confirm_soon(results)
            except Exception as exc:   # noqa: BLE001 - this close does nothing, the next close carries on
                self.service.state["option_lane"] = {"at": at.isoformat(),
                                                     "state": f"failed: {type(exc).__name__}: {exc}"[:300]}
                # review A F-12: closes failed in a row; monitor_build.monitoring_causes turns it into the monitoring alert
                store.option_lane_failed_closes = int(getattr(store, "option_lane_failed_closes", 0) or 0) + 1
                _log.warning("option_lane_close_failed error=%s closes_in_a_row=%d", type(exc).__name__,
                             store.option_lane_failed_closes, exc_info=True)
        self.task = asyncio.ensure_future(run())
        return self.task

    @staticmethod
    async def _alert_counts(deps, at: datetime) -> dict:
        """Review A F-1: the session's lane alerts decided vs sent ({"alerts_today": {decided, sent, confirming,
        not_sent}}, record.alert_counts) for the System page; {} when the recorder cannot say (a test's)."""
        counts = getattr(getattr(deps, "recorder", None), "counts", None)
        if counts is None:
            return {}
        try:
            return {"alerts_today": await asyncio.to_thread(counts, at.astimezone(IST).date())}
        except Exception as exc:   # noqa: BLE001 - the counts are information only; logged, the close's summary stays
            _log.warning("option_lane_alert_counts_failed error=%s", type(exc).__name__)
            return {}

    def again_after_scan(self) -> asyncio.Future:
        """T-3704: the Next up scan of a 5-minute close found a shock (option_lane.shock) after this close's lane run
        may already have started: the lane runs once more for the same close as soon as that run is done, so the shock
        is decided seconds after the scan, not at the next 1-minute close. The run is the same as any (decided triggers
        are never decided again), so a second run changes nothing else."""
        async def again() -> None:
            if self.task is not None and not self.task.done():
                await asyncio.wait([self.task])
            self.start(self.service.clock())
        task = asyncio.ensure_future(again())
        self.confirms.add(task)   # held until done, as the confirm wakes
        task.add_done_callback(self.confirms.discard)
        return task

    def confirm_soon(self, results: list) -> asyncio.Future | None:
        """T-3701 (live 16 Nov 2026, PAGEIND NOV 31000 PE: decided ALERTED 14:10:07, sent 14:11:07): a lane alert held
        for the Desk's confirmation step (alerts/service._hold_for_confirmation, T-3549: two passing Desk passes at least
        confirm_seconds apart, each on a fresh live quote) waited for the 30-second worker passes. An ALERTED decision on
        the live store now runs those two Desk passes itself (early_exit.run_once: the row's fresh live quote, the same
        Desk checks, the same lifecycle step): one at once and one confirm_seconds later, so a passing alert sounds
        about 10-15 s after its decision. Nothing about the rule changes: a failing pass restarts the count, a card is
        Ready only once its alert is sent, and the regular passes carry on. Each close's alerts get their own wake
        (run_once is single-flight, so two wakes never overlap a pass)."""
        if getattr(self.service.store, "mode", "LIVE") != "LIVE" or not any(
                getattr(r, "state", None) == record.ALERTED for r in results or ()):
            return None
        task = asyncio.ensure_future(self._confirm())
        self.confirms.add(task)
        task.add_done_callback(self.confirms.discard)
        return task

    async def _confirm(self) -> None:
        from ideas.alerts import service as alert_service
        try:
            cfg = await asyncio.to_thread(alert_service.lifecycle_config)
            began = clk.monotonic()
            if not await self._desk_pass():
                return
            await clk.sleep(max(0.0, float(cfg["confirm_seconds"]) + CONFIRM_MARGIN_S - (clk.monotonic() - began)))
            await self._desk_pass()
        except Exception as exc:   # noqa: BLE001 - the regular worker passes confirm it, as before
            _log.warning("option_lane_confirm_failed error=%s", type(exc).__name__, exc_info=True)

    async def _desk_pass(self) -> bool:
        """One Desk worker pass now (early_exit.run_once); a pass already running is waited out. False: left to the
        regular passes."""
        from ideas.ideas import early_exit
        url = getattr(getattr(self.service, "settings", None), "trade_tracker_url", None)
        for _ in range(CONFIRM_TRIES):
            if (await early_exit.run_once(self.service.store, url)).get("skipped") != "busy":
                return True
            await clk.sleep(CONFIRM_BUSY_S)
        _log.info("option_lane_confirm_left_to_worker reason=worker pass busy")
        return False

    async def deps(self) -> LaneDeps:
        svc = self.service
        tokens, contracts = await svc.catalogue()
        roots = [r for r in INDEX_SPOT_NAMES if r == "NIFTY" or contracts.get(r)]
        targets, _skipped = index_targets({"index_targets": roots})
        # the config files (ideas.yaml, early_exit.yaml, my_strategies.yaml) are read on a worker thread, never on the
        # event loop; the same files and values as before, read once per close
        params, mine, grades = await asyncio.to_thread(_configs, svc)
        return LaneDeps(params=params, tokens=tokens, contracts=contracts, mine=mine, grades=grades,
                        index_tokens={t.root: t.token for t in targets}, bars=self.bars,
                        quote_reader=liquidity.prefetch_contract_quotes, watchlist=self.watchlist,
                        prev_levels=self.prev_levels, signals=lambda at: self.signals(at, tokens, contracts),
                        clock=svc.clock, monotonic=clk.monotonic, recorder=record.StoreRecorder(svc.store),
                        schedule=self._schedule(), pending=self.pending, follow=self.follow,
                        scanner=getattr(getattr(svc, "next_up", None), "lane_rows", None),
                        shock=getattr(getattr(svc, "next_up", None), "shock_rows", None),
                        ban=lambda day: ban_gate.status(getattr(svc, "ban_list", None), day),
                        first_bar=lambda token, day: bar_source.first_bar(token=token, day=day), bar_levels=True,
                        sleep=clk.sleep)

    def _schedule(self):
        """The service's loaded session schedule (None: shared.session loads it): no file stat on the event loop."""
        return getattr(getattr(self.service, "sessions", None), "schedule", None)

    async def bars(self, token: int, interval: str, since: datetime) -> list:
        """The series' closed bars once this close's read is in (at most BARS_S, T-3465: the limiter now keeps that
        bound for this urgent read too). A read not done in time raises BarsLate: the runner skips that row this close
        with a warning (runner._bars_of) instead of judging it on the bars held before, and the next close reads again."""
        svc = self.service
        done = await svc._prefetch([(token, interval, since)], svc.clock(), True, clk.monotonic() + BARS_S)
        if not all(done):
            raise BarsLate(f"bars not read within {BARS_S:g} s (limiter busy or read failed)")
        return svc.cache.bars(token, interval, since)

    def watchlist(self, day: date) -> dict | None:
        """The evening list for ``day``, read again at most every LIST_TTL_S; unreadable: no list (said in the log)."""
        memo = self._list
        if memo is not None and memo[0] == day and clk.monotonic() - memo[1] < LIST_TTL_S:
            return memo[2]
        from ideas import tomorrow_watchlist_read
        from ideas.paper_ledger import PaperLedger, ledger_path
        try:
            row = tomorrow_watchlist_read.read(PaperLedger(ledger_path(self.service.store.database_path)), day.isoformat())
        except Exception as exc:  # noqa: BLE001 - the index rows and My strategies still run
            _log.warning("option_lane_watchlist_unreadable session=%s error=%s", day, type(exc).__name__)
            row = None
        body = row["body"] if row else None
        self._list = (day, clk.monotonic(), body)
        return body

    def prev_levels(self, day: date, roots: tuple) -> dict[str, tuple[float, float]]:
        """{root: (high, low)} of the session before ``day`` from the stored day candles (once a day)."""
        if self._prev is not None and self._prev[0] == (day, roots):
            return self._prev[1]
        out = previous_levels(self.service.store, day, roots, self._schedule())
        self._prev = ((day, roots), out)
        if (gone := missing_levels(out, roots)):   # T-3494: the ops board's lane state names them
            _log.warning("option_lane_levels_missing session=%s roots=%s", day.isoformat(), ",".join(gone))
        self.service.state["option_lane_levels_missing"] = {"session": day.isoformat(), "roots": gone}
        return out

    async def signals(self, at: datetime, tokens: dict, contracts: dict) -> list[dict]:
        """The My strategies signals of the candles closed by ``at`` (my_strategies.scan, unchanged): only in the minutes
        after a live setup's candle closed (my_strategies.due), and once a session to warm its indicators."""
        svc = self.service
        settings = await asyncio.to_thread(my_strategies.load)   # a config file read: off the event loop
        schedule = self._schedule()
        day = at.astimezone(IST).date()
        live = settings.live()
        if not live or (not my_strategies.due(settings, at, schedule) and self._warmed_day == day):
            return []
        session_start = shared.session.fetch_start(day, schedule=schedule)
        index_list, _ = index_targets({"index_targets": list(settings.index_roots)})
        roots = listed_roots(contracts, day)   # an underlying with no contract listed today is never scanned
        indexes = {t.root: t.token for t in index_list if t.root in roots}
        wanted = [(root, token, True) for root, token in indexes.items()]
        if any(s.universe not in ("index", "other_index", "NIFTY", "BANKNIFTY") for s in live):
            listed = None if any(s.watchlist is None for s in live) else frozenset().union(*(s.watchlist for s in live))
            wanted += [(s, tokens[s], False) for s in sorted(roots) if s in tokens and s not in indexes
                       and (listed is None or s.upper() in listed)]
        warm_from = shared.session.fetch_start(day - timedelta(days=settings.warm_days), schedule=schedule)
        cold = [token for _, token, _ in wanted if (day, token) not in self._warm]
        deadline = clk.monotonic() + BARS_S
        ok = await svc._prefetch([(token, "15m", warm_from) for token in cold], at, False, deadline)
        self._warm.update((day, token) for token, got in zip(cold, ok) if got)
        self._warmed_day = day
        newest = max((c for c in (my_strategies.latest_close(s.minutes, at, schedule) for s in live) if c is not None),
                     default=None)

        def behind(token: int) -> bool:
            held = svc.cache.bars(token, "1m", session_start)
            return newest is not None and (not held or held[-1].ts + timedelta(minutes=1) < newest)
        await svc._prefetch([(token, "1m", session_start) for _, token, _ in wanted if behind(token)], at, True, deadline)
        nifty_token = indexes.get("NIFTY")
        nifty = svc.cache.bars(nifty_token, "1m", session_start) if nifty_token is not None else None
        trend = any(s.config["extras"]["day_week_trend"]["enabled"] for s in live)
        day_keys = {t.root: t.daily_key for t in index_list} if trend else {}
        stored = await asyncio.to_thread(svc.store.daily_bars_since, sorted(day_keys.values()),
                                         day - timedelta(days=400)) if day_keys else {}
        rows = []
        for root, token, is_index in wanted:
            expiries = [c.expiry for c in contracts.get(root, []) if c.expiry >= day]
            closed_days = [(b.session, float(b.close)) for b in stored.get(day_keys.get(root), [])] if root in day_keys else None
            rows.append(my_strategies.Row(root, is_index, my_strategies.series_of(
                svc.cache.bars(token, "15m", warm_from), svc.cache.bars(token, "1m", session_start), day, schedule),
                min(expiries).isoformat() if expiries else None, token, closed_days))
        if self._seen and next(iter(self._seen.values())).astimezone(IST).date() != day:
            self._seen.clear()
        signals, stats = await asyncio.to_thread(my_strategies.scan, settings, rows, nifty, at, self._seen)
        svc.state["option_lane_my_strategies"] = {"at": at.isoformat(), **stats, "problems": list(settings.problems)}
        return signals

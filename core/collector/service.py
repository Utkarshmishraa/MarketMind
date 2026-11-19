"""Supervised runner of the signal engine: collector + bars + indicators + optional strategy + gateway (design 3.2, D6).

One process (``mia-collector.service``, loopback :8005): a Twisted ticker thread (collector.py), this asyncio loop,
and uvicorn serving ``/health`` ``/state`` ``/signals``. Nothing numeric is imported at module level: the CPU guard
(guard.py) runs first in ``main`` and ``Engine.start`` imports the numeric modules afterwards, so a machine without
the optional packages still starts, reports ``DISABLED MISSING_PACKAGE: ...`` and stays supervised.

Decision support only: no order API, no notifier. Signals go to the Orchestrator through gateway.py.
"""
from __future__ import annotations

import asyncio
import json
import logging
import math
import os
import re
import signal as os_signal
import statistics
import time
from collections import deque
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

from . import ENGINE_VERSION, capabilities, index_feed, loop_slice, scanner as scanner_mod
from shared.contracts.archive_copy import outbox as archive_outbox
from shared.contracts.kite_history import HISTORY_COMPLETE_GRACE_SECONDS
from shared.contracts.kite_names import BSE_INDEX_ROOTS
import shared.data_dirs   # T-2519: the one list of the data folders

from .config import CORE_ROOT, Config, ConfigError, load_config
from .guard import apply_cpu_guard, gpu_evidence
from .loop_lag import LoopLag
from .health import (build_health, capture_state, clock_skew_alarm, count_signals, disabled_config_health, disk_free_mb,
                     late_ticks_view, readiness, segment_view)
from .types import Bar, MarketContext, Signal, SymbolState
from .telemetry import emitter

IST = timezone(timedelta(hours=5, minutes=30))
CALENDAR_PATH = CORE_ROOT / "config" / "market_calendar.json"
INSIGHT_DATA_BASE_ENV = "INSIGHT_DATA_BASE_URL"
INSIGHT_DATA_BASE_DEFAULT = "http://127.0.0.1:8004"
INSIGHT_CACHE_ENV = "INSIGHT_DATA_CACHE"
INDEX_JOIN_WAIT_S = 5.0                      # an index minute waits this long for its FUT volume, then goes without
TICK_LOOP_S = 1.0
FIFTEEN_MIN_EMAS = (21, 44, 200)             # EMA200 for the 44 EMA rule, EMA21 / EMA44 for S02's trend (T-3100)
SKEW_SAMPLES = 500
SESSIONS_MARGIN = 2
# T-2494: a failed gap refill is asked again after these waits (then every last one) until it succeeds or the day ends.
# Technical bound, no trading value: each try is one or two history reads through market-data's shared Kite limiter.
REFILL_RETRY_S = (30.0, 60.0, 120.0, 300.0)
# T-4045: a one-minute socket break is refilled once from Kite's settled candle of that minute (one pass, no retry);
# at most this many such passes a day. Technical bound, no trading value: a pass is one or two history reads per symbol
# through the shared Kite limiter (warmup.rest_calls_per_second, at most 3/s).
MINUTE_REFILL_DAY_CAP = 20
BREAKS_SHOWN = 20             # T-4075 (3): the day's newest feed breaks listed in /health gap_refills (a display bound)
log = logging.getLogger("collector.service")
# T-850: index runtimes are keyed by their Kite spot name ("NIFTY 50", "NIFTY BANK"): single inner spaces are valid
_SYMBOL_RE = re.compile(r"(?=.{1,40}$)[A-Z0-9&-]+(?: [A-Z0-9&-]+)*")


emit = emitter(log)


# --- exchange calendar (read directly: the engine must not import another service) -------------------------------
def load_calendar(path: Path = CALENDAR_PATH) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def is_trading_day(day: date, calendar: dict) -> bool:
    """shared.session's one trading-day answer (T-956) on this engine's loaded calendar data: True only on an OPEN
    day; a weekend, holiday, pending special session or UNKNOWN day (no verified calendar / schedule) is NOT a trading
    day for the engine (fail closed: no session, no signals)."""
    from .bars import current_schedule
    return current_schedule().with_calendar(calendar).is_trading_day(day) is True


def session_open(now: datetime, calendar: dict) -> bool:
    """Trading day AND inside that day's continuous session from config/session_schedule.yaml (T-360)."""
    from .bars import in_session
    t = now.astimezone(IST)
    return is_trading_day(t.date(), calendar) and in_session(t)


def segment_open(now: datetime, calendar: dict, segment: str) -> bool:
    """T-4046: trading day AND ``segment`` (a config/session_schedule.yaml segment) inside its own continuous session."""
    from .bars import in_session
    t = now.astimezone(IST)
    return is_trading_day(t.date(), calendar) and in_session(t, segment)


def capture_open(now: datetime, calendar: dict) -> bool:
    """T-4046 (live 17 Nov 2026 15:28: readiness said OFF_MARKET and the raw capture "Market closed" while futures and
    options traded to 15:40): capture is expected while ANY segment the stream carries trades continuously
    (collector.STREAM_SEGMENTS: stocks and indexes to the CM_CAS close, futures and options to the FO close, each from
    the session owner). ``session_open`` stays the stocks' own session: stock bars, signals and the scanner."""
    from .collector import STREAM_SEGMENTS
    return any(segment_open(now, calendar, segment) for segment in STREAM_SEGMENTS)


def segment_phases(now: datetime, calendar: dict) -> dict:
    """T-4046: {segment: phase} of the stream's segments at ``now`` (shared.session.Schedule.segment_phase: continuous,
    closing_auction, closed, ...; ``unknown`` on an unverified day)."""
    from .bars import current_schedule
    from .collector import STREAM_SEGMENTS
    sched = current_schedule().with_calendar(calendar)
    return {segment: sched.segment_phase(now, segment) for segment in STREAM_SEGMENTS}


def closer_active(now: datetime, calendar: dict) -> bool:
    """T-644: the bar closer runs on a trading day from the session open on, NOT only inside the session. The last
    minute (15:14 in the CAS era) closes at session end + grace, and no continuous-session tick can follow it (later
    ticks are closing-auction ticks, out of session), so a closer gated on ``session_open`` never closed that minute or
    the buckets ending at the session end. After the end the flushes are no-ops: builders hold session minutes only."""
    from .bars import session_window
    t = now.astimezone(IST)
    w = session_window(t.date())
    return w is not None and is_trading_day(t.date(), calendar) and t.timetz().replace(tzinfo=None) >= w[0]


IDLE_RETRY_ENV = "MARKETMIND_COLLECTOR_IDLE_RETRY_S"
IDLE_RETRY_DEFAULT_S = 900.0
# Minutes relative to the day's schedule: from the CM_CAS open minus 45 to the F&O close plus 5 (regular day
# 08:30-15:45 IST; Muhurat 8 Nov 2026 13:35-15:45). Trading days only.
RETRY_WINDOW = (-45, 5)


def at_time(value: Any, day: date) -> datetime | None:
    """A configured time for ``day`` as an IST datetime: a fixed 'HH:MM' (policy literal) or a schedule anchor such as
    'CM_CAS.open-30m' / 'FO.close' resolved through shared.session for that day's era (special sessions included).
    None when the anchor has no era that day (callers fail closed)."""
    import shared.session
    from .bars import current_schedule
    t = shared.session.resolve_time(value, day, current_schedule())
    return datetime.combine(day, t, IST) if t is not None else None


def _session_open_at(day: date) -> datetime | None:
    """The schedule's continuous open of ``day`` (bars.session_open_at; Muhurat 8 Nov 2026 = 14:20); None: no era."""
    from .bars import session_open_at
    return session_open_at(day)


def retry_window_open(epoch: float, calendar: dict) -> bool:
    """R-095: True when a fast Kite-session retry is worthwhile (trading day, CM_CAS open - 45 min .. F&O close + 5 min
    of that day's schedule)."""
    from .bars import current_schedule
    t = datetime.fromtimestamp(epoch, timezone.utc).astimezone(IST)
    if not is_trading_day(t.date(), calendar):
        return False
    sched = current_schedule()
    opened, closed = sched.open_time(t.date(), "CM_CAS"), sched.close_time(t.date(), "FO")
    if opened is None or closed is None:
        return False
    start = datetime.combine(t.date(), opened, IST) + timedelta(minutes=RETRY_WINDOW[0])
    end = datetime.combine(t.date(), closed, IST) + timedelta(minutes=RETRY_WINDOW[1])
    return start <= t < end


def _session_count(history) -> int:
    """Distinct IST session dates in a list of 1m bars (T-410: the warm-up depth actually loaded)."""
    return len({b.ts_open.astimezone(IST).date() for b in history})


class SymbolRuntime:
    __slots__ = ("symbol", "token", "kind", "builder", "stack", "ind5", "ind15", "ind60", "state", "pdc", "bars5",
                 "today", "vol_missing", "has_fut", "gap_pending", "last_close", "pending_idx", "fut_vol", "fut_builder",
                 "vol_hist_ok", "warm", "scan", "pdc_from_tick", "dup_minutes", "hist_sessions", "last_tick", "gap_bar5_open",
                 "bar_holes")

    def __init__(self, symbol, token, kind, has_fut):
        self.symbol, self.token, self.kind, self.has_fut = symbol, token, kind, has_fut
        self.state = SymbolState(symbol)
        self.pdc = None
        self.today: list[Bar] = []
        self.vol_missing: set = set()
        self.gap_pending = False
        self.gap_bar5_open = None   # a one-minute websocket gap: suppress its containing 5m close, then resume
        self.bar_holes: list = []   # T-1176: [start, end) IST minutes a gap touched and no refill made whole (GET /bars)
        self.last_close = None
        self.pending_idx: dict = {}
        self.fut_vol: dict = {}
        self.warm = False
        self.vol_hist_ok = True
        self.scan = None                 # scanner.SymbolScan (set by Engine.start)
        self.pdc_from_tick = False
        self.dup_minutes = 0
        self.last_tick = None            # T-791: (ltp, tick time) kept even during warm-up, for display only
        self.hist_sessions = None        # T-410: prior sessions of 1m history the series were seeded from


class _Series:
    """Series of one symbol built off-loop and installed atomically."""


class Engine:
    """All engine state. ``port`` / ``fetch`` / ``now`` / ``history_dir`` are injectable so tests need no Kite."""

    def __init__(self, cfg: Config, *, mia_root: Path | None = None, port=None, credentials: Callable | None = None,
                 now: Callable[[], datetime] | None = None, fetch=None, gateway=None, history_dir: Path | None = None,
                 calendar: dict | None = None, insight_cache: Path | None = None, auto_backfill: bool = True,
                 collector_kwargs: dict | None = None):
        self.cfg = cfg
        self.mia_root = Path(mia_root or CORE_ROOT)
        self.port, self.credentials = port, credentials
        self.stream_keys = None              # T-3408: collector.StreamKeys, which key each WebSocket connection runs on
        self.now = now or (lambda: datetime.now(timezone.utc))
        self.fetch, self.gateway = fetch, gateway
        self.history_dir = history_dir
        self.calendar = calendar if calendar is not None else load_calendar()
        env_cache = os.environ.get(INSIGHT_CACHE_ENV)
        self.insight_cache = insight_cache or (Path(env_cache) if env_cache else None)
        self.auto_backfill = auto_backfill
        self.collector_kwargs = dict(collector_kwargs or {})
        self.packages: dict = {}
        self.universe_error: str | None = None
        self.store_error: str | None = None
        self.disabled = False
        self.runtimes: dict[str, SymbolRuntime] = {}
        self.fut_symbols: dict[str, str] = {}
        self.collector = None
        self.raw_capture = None              # MVP-004..008: capture_pool.RawCapture (None: capture.raw off or not built)
        self.raw_compacted: date | None = None   # the last day whose raw spool was compacted after the stream stopped
        self.state_store = None
        self.research = None                 # strategy_lab research strategies (observe-only)
        self.research_error: str | None = None   # why research is off (a degraded flag; capture and signals go on)
        self.tick_loop_errors = 0            # review 26 Oct #2: exceptions caught in the quiet-minute closer
        self._tick_loop_logged = -1e18
        self.parquet = None
        self.spool = None
        self.minute_counts = None   # T-2457 (spool.MinuteCounts)
        self.warmup = {"state": "idle", "done": 0, "total": 0, "rest_calls": 0, "failed": 0}
        self.skews: deque = deque(maxlen=SKEW_SAMPLES)
        self.tasks: list[asyncio.Task] = []
        # T-2992: event-loop lag, sampled in session; observe-only (health block + one event per window over the limit)
        self.loop_lag = LoopLag(active=lambda: capture_open(self.now(), self.calendar),
                                on_high=lambda summary: emit("collector_loop_lag_high", **summary))
        self.delivery_tasks: set = set()
        self.delivery_failures = 0   # T-3510: signal deliveries / contract-bar writes whose task raised (was lost silently)
        self.session_day: date | None = None
        self.eod_done: date | None = None
        self.spool_cleaned: date | None = None   # T-1551: the day clean_spool last ran
        self.last_flush = 0.0
        self.disk = {"free_mb": None, "low": False, "spool_mb": None}
        self.indicator_backend: str | None = None
        self.recovering = False
        self._mods: dict = {}
        self.backfills = 0
        self.scanner = None              # scanner.ScannerState (R-088); display/observe only
        self.schedule_check: dict | None = None      # T-360: last data-vs-schedule validation (start of session)
        self._warm_cred_missing = False  # R-095: start_session ran with no usable Kite credential; re-warm once on login
        # T-1552 / T-1553 stage 3: option contracts leased into the stream (collector/leases.py), by token / symbol
        self.contracts: dict = {}
        self.contract_symbols: dict = {}
        self.stream_stocks: dict = {}        # T-3050: stream-only stocks' bars-only runtimes, by token
        self.lease_counts = {"started": 0, "ended": 0, "backfills": 0, "backfill_failed": 0, "backfill_bars": 0}
        # T-2494: gap refills in flight (held), waiting (retry / last minute settling), one at a time per symbol
        self.refill_tasks: set = set()
        self._refill_due: dict[str, dict] = {}
        self._refill_locks: dict[str, asyncio.Lock] = {}
        self._gap_seq: dict[str, int] = {}
        self.refill_counts = {"deferred": 0, "due": 0, "retried": 0}
        # T-4045: one-minute break refills waiting for their minute to settle, the pass in flight, today's pass count
        self._minute_refills: list[dict] = []
        self._minute_refill_running = False
        self._minute_refill_error: str | None = None
        self.minute_refill_counts = {"day": None, "passes": 0, "capped": 0, "refilled": 0, "failed": 0}
        # T-4232: the index spots' incidents (silent / series behind), by spot: since, state, next refill try, tries
        self._index_incidents: dict[str, dict] = {}
        self.index_feed_counts = {"day": None, "incidents": 0, "refills": 0, "refilled": 0, "failed": 0}
        # T-3593: each stock's first bar from Kite's settled candle (collector/first_bar.py): the day, its records by
        # symbol, the read in flight, and the stock signals sent today (the no-retract note counts them)
        self.first_bar: dict = {"day": None, "by_symbol": {}, "running": False}
        self._sent_today: dict[tuple[str, str], int] = {}   # (session, symbol) -> stock signals sent

    # -- lifecycle ------------------------------------------------------------------------------------------------
    async def start(self) -> None:
        """Probe packages and the universe; build components. Never raises: problems become DISABLED/DEGRADED."""
        self.packages = await asyncio.to_thread(capabilities.probe)
        status, reason = capabilities.status_reason(self.cfg, self.packages)
        if status != "READY":
            self.disabled = True
            emit("engine_disabled", reason=reason)
            return
        try:
            from . import bars, collector, indicators, spool, state, store, warmup
            self._mods = dict(bars=bars, collector=collector, indicators=indicators, spool=spool, state=state,
                              store=store, warmup=warmup)
            self.indicator_backend = indicators.active_implementation()
            self.stream_keys = self.stream_keys or collector.StreamKeys()
            universe = collector.load_universe(self.cfg, self.mia_root, self.insight_cache, self.history_dir)
        except Exception as exc:
            name = type(exc).__name__
            self.universe_error = ("NO_UNIVERSE (run marketmind data bootstrap)" if name == "NoUniverse"
                                   else f"IMPORT_ERROR: {name}")
            self.disabled = True
            emit("engine_disabled", reason=self.universe_error)
            return
        root = self.cfg.data_root
        # Capture first (architecture review 26 Oct #1): the collector is built whenever a universe and the spool exist.
        # A store or research failure turns signals off (DISABLED / a degraded flag) but never stops tick capture; the
        # research init used to `return` before the collector was built, so capture silently never started.
        try:   # T-2457: the day's ticks and closed 1-minute bars per minute, kept in the spool's day folder
            self.minute_counts = spool.MinuteCounts(root)
            # T-3536: the tick spool refuses writes below the engine's disk floor (data.disk.min_free_mb), counted
            # T-3864: the spool's once-a-second fsync waits for the disk in its own thread, never on this event loop
            self.spool = spool.SpoolWriter(root, counts=self.minute_counts,
                                           min_free_mb=self.cfg.data.disk.min_free_mb, background_sync=True)
        except Exception as exc:
            self.spool = None
            self._storage_failed(exc)
        try:
            self.state_store = state.StateStore(root / "state" / "engine.sqlite3", self.cfg.rules.cooldown.minutes)
            self.parquet = store.ParquetStore(root, preserve_candle_symbols=self.cfg.universe.indices)
        except Exception as exc:
            self._storage_failed(exc)
        self.universe = universe
        self.fut_symbols = {sym + collector.FUT_SUFFIX: sym for sym in universe.volume_token}
        for sym, token in universe.tokens.items():
            self.runtimes[sym] = SymbolRuntime(sym, token, universe.kinds.get(sym, "STOCK"), sym in universe.volume_token)
        self._new_stream_stocks()
        self.scanner = scanner_mod.ScannerState(self.cfg.scanner)
        for sym, rt in self.runtimes.items():
            rt.scan = self.scanner.add(sym, rt.token, rt.kind)
        if self.gateway is None:
            from .gateway import Gateway
            self.gateway = Gateway(self.cfg, store=self.state_store)
        if self.port is None:
            # T-2669: the Collector owns reconnects. T-3408: the engine's connection stays on one key (StreamKeys)
            self.port = collector.KiteTickerAdapter(mode=self.cfg.ws.mode, credentials=self.stream_keys.engine,
                                                    on_rejected=self.stream_keys.reject)
        # T-4046: the feed is watched, and a break is a gap, while any segment of the stream trades (stocks to their
        # close, futures and options to theirs); it was the stocks' session alone
        kwargs = {"on_gap": self._on_gap, "in_session": lambda epoch: capture_open(
            datetime.fromtimestamp(epoch, timezone.utc), self.calendar),
            "idle_retry_s": float(os.environ.get(IDLE_RETRY_ENV) or IDLE_RETRY_DEFAULT_S),
            "retry_window": lambda epoch: retry_window_open(epoch, self.calendar),
            "stream_due": collector.stream_due}            # audit #18: no ticker while the market is quiet
        if self.credentials:
            kwargs["credentials"] = self.credentials
        kwargs.update(self.collector_kwargs)      # tests: clock, poll_s, in_session
        factory = kwargs.pop("capture_port_factory", None)
        if self.spool is not None and "raw" not in kwargs:
            kwargs["raw"] = self.raw_capture = self._build_raw_capture(collector, kwargs, factory)
        if self.spool is not None:
            self.collector = collector.Collector(self.cfg, self.port, self.spool, universe, **kwargs)
            self.collector.on_bar_lease_end = self._on_bar_lease_end
            self.collector.hold(self.on_held_tick)    # T-2067: ticks are spooled, the bar path waits for start_session
        try:   # research strategies (observe-only): an invalid spec file or ledger leaves them off, never the engine
            from . import research as research_mod
            db = root / "state" / "engine.sqlite3"
            self.research = research_mod.ResearchLab(lambda: state.connect_db(db))
        except Exception as exc:
            self.research = None
            self.research_error = type(exc).__name__
            emit("research_disabled", reason=self.research_error)
        if self.raw_capture is not None:
            try:   # MVP-004: the day's plan (reads the cached NFO list and daily bars) off the event loop
                await asyncio.to_thread(self._plan_raw_capture, self.raw_capture, self._today())
            except Exception as exc:
                emit("raw_capture_plan_failed", error=type(exc).__name__)
        emit("engine_started", symbols=len(self.runtimes), backend=self.indicator_backend, mode=self.cfg.gateway.mode,
             capture=self.collector is not None, research=self.research is not None)

    # -- MVP-004..008: the raw capture plane ------------------------------------------------------------------------
    def _build_raw_capture(self, collector_mod, kwargs: dict, factory=None):
        """capture_pool.RawCapture over the data root, or None when ``capture.raw`` is off or it cannot be built (the
        engine's capture never depends on it). The extra connections are Kite ports of the one WebSocket owner."""
        other_factory = kwargs.pop("capture_other_port_factory", None)   # tests: the second key's fake ports
        other_ready = kwargs.pop("capture_other_ready", None)
        ccfg = getattr(self.cfg, "capture", None)
        if ccfg is None or not ccfg.raw:
            return None
        try:
            from . import capture_pool
            from .capture_pool import RawCapture
            in_session = kwargs.get("in_session") or (lambda epoch: capture_open(
                datetime.fromtimestamp(epoch, timezone.utc), self.calendar))
            keys = self.stream_keys
            if factory is None and isinstance(self.port, collector_mod.KiteTickerAdapter):
                # T-3408: the engine key's extras on the engine's key only; the second key's on the other logged-in key
                factory = lambda: collector_mod.KiteTickerAdapter(   # noqa: E731 - a test port: none
                    mode="full", credentials=keys.engine_extra, on_rejected=keys.reject,
                    missing="the engine's Kite key is not logged in")
                other_factory = other_factory or (lambda: collector_mod.KiteTickerAdapter(   # noqa: E731
                    mode="full", credentials=keys.other, on_rejected=keys.reject,
                    missing=capture_pool.other_key_idle(keys.engine_account)))
            raw = RawCapture(self.cfg.data_root, raw=True, extra_connections=ccfg.extra_connections,
                             other_key_connections=ccfg.other_key_connections, other_port_factory=other_factory,
                             other_ready=other_ready or keys.other_ready,
                             per_connection=ccfg.per_connection, min_free_mb=ccfg.min_free_mb,
                             max_pending=ccfg.max_pending, silent_after_s=ccfg.silent_after_s, port_factory=factory,
                             clock=kwargs.get("clock") or time.time, in_session=in_session,
                             reconnect=(self.cfg.ws.reconnect_interval_s, self.cfg.ws.reconnect_max_s,
                                        self.cfg.ws.reconnect_jitter), threaded=True,
                             budget={"keep_raw_sessions": ccfg.keep_raw_sessions, "warn_days": ccfg.budget_warn_days,
                                     "act_days": ccfg.budget_act_days, "outbox": archive_outbox()},
                             coverage_every_s=ccfg.coverage_every_s)
            if keys is not None:   # committee review 13 Nov 2026: the capture leaves a key before the engine moves onto it
                keys.on_engine_move = raw.release_key
            return raw                                  # planned off the loop in start() (plan_raw_capture_now)
        except Exception as exc:
            emit("raw_capture_disabled", error=type(exc).__name__)
            return None

    def _plan_raw_capture(self, raw, day: date) -> None:
        """The day's intended F&O universe and the extra connections' lists (instruments.plan: index options near the
        money, then the most traded stocks' options near the money, then futures), from market-data's cached instrument
        list of the day and the previous session's close (no Kite call). Planned once per day (start / start_session),
        so the set never moves in the session. No list: nothing extra is subscribed and the coverage record says so.
        T-3531: the order starts with every leg of every open position (``_position_tokens``) and the contracts the
        strategy engine published as under evaluation (``read_evaluating``); T-3515: BFO (every BSE index) is intended
        when ``capture.bfo`` is on, from the day's BFO list."""
        from .capture_pool import read_evaluating, read_rotation, write_rotation
        from .instruments import (KITE_INSTRUMENTS_PER_CONNECTION, IdentityBook, PlanRules, bands, intended_universe,
                                  resolve_ids, rotate, split, tier_tokens, tiers)
        c = self.cfg.capture
        exchanges = ("NFO", "BFO") if c.bfo else ("NFO",)
        book = IdentityBook.for_day(self.insight_cache, day, exchanges)
        # T-3662 (owner 16 Nov 2026: no index restricted): every BSE index of the one index list (kite_names:
        # SENSEX, BANKEX, SENSEX50), never a second list in the config
        universe = intended_universe(book.by_token.values(), day, BSE_INDEX_ROOTS if c.bfo else ())
        held = set(self.universe.subscribe_tokens()) if getattr(self, "universe", None) is not None else set()
        rules = PlanRules(index_expiries=c.index_expiries, index_strikes=c.index_strikes,
                          stock_underlyings=c.stock_underlyings, stock_expiries=c.stock_expiries,
                          stock_strikes=c.stock_strikes, index_wing_strikes=c.index_wing_strikes,
                          stock_wing_strikes=c.stock_wing_strikes, future_months=c.future_months)
        spot, traded_value = self._previous_session(universe, day)
        positions = self._position_tokens(raw, day, universe)
        evaluating = resolve_ids(universe, read_evaluating(raw.root)[: c.evaluating_max])
        ranked = tiers(universe, held, rules, spot, traded_value, positions, evaluating)
        # T-3579: a share of the slots rotates through what the plan cannot hold (classes 1-3 pinned), once per day
        slots = (raw.extra_connections + raw.other_key_connections) * min(raw.per_connection,
                                                                          KITE_INSTRUMENTS_PER_CONNECTION)
        order, rotation, ledger = rotate(ranked, slots, c.rotation_share, read_rotation(raw.root), day)
        if universe:
            write_rotation(raw.root, day.isoformat(), ledger)
        # T-3408: the engine key's extras first, the rest of the same order on the second key (no contract on both)
        lists, other = split(order, raw.extra_connections, raw.other_key_connections, raw.per_connection)
        lists_of = ", ".join(f"{x} list {book.source[x]}" for x in exchanges if x in book.source)
        note = (f"no NFO instrument list for {day.isoformat()}: nothing extra subscribed" if not universe
                else f"{lists_of}; {len(positions)} position legs and {len(evaluating)} evaluated contracts first; "
                     "near the money from the previous close"
                     + (f"; {rotation['today']:,} of {rotation['pool']:,} unplanned contracts rotated in today"
                        if rotation["today"] else ""))
        if c.bfo and "BFO" in book.missing:
            note += f"; no BFO instrument list for {day.isoformat()}: BSE contracts not planned"
        raw.set_plan(day, universe, lists, note, tier_map=tier_tokens(ranked), other_lists=other,
                     band_map=bands(universe, rules, spot), rotation=rotation)

    def _position_tokens(self, raw, day: date, universe) -> set:
        """T-3531 class 1: the tokens of every leg of every open personal position. The trades service leases each
        held contract on the engine's connection as tier D (trades.live_ticks, the existing internal read; no new call),
        so the legs are: today's tier-D watch and bar leases, today's keep ledger D entries, and the newest earlier
        keep ledger's D entries (a carried position before the trades service re-leases it), the latter resolved by
        canonical id through that day's own instrument lists (a token can be reused after an expiry)."""
        from .instruments import IdentityBook, resolve_ids
        from .raw_retention import keep_path, load_keep
        tokens: set = set()
        c = getattr(self, "collector", None)
        try:
            tokens |= {int(t) for t, v in dict(getattr(c, "_watch_tier", None) or {}).items() if v and v[0] == "D"}
            tokens |= {int(t) for t, v in dict(getattr(c, "_bar_lease", None) or {}).items()
                       if isinstance(v, dict) and v.get("tier") == "D"}
        except (TypeError, ValueError, IndexError):
            pass
        tokens |= raw.keep.tokens(day, "D")
        today = keep_path(raw.root, day).name
        earlier = sorted(p for p in (raw.root / "capture").glob("keep-*.json") if p.name < today) \
            if (raw.root / "capture").is_dir() else []
        if earlier:
            before = date.fromisoformat(earlier[-1].name[len("keep-"):-len(".json")])
            held, _why = load_keep(raw.root, before)
            legs = [t for t, tiers in (held or {}).items() if "D" in tiers]
            if legs:
                book = IdentityBook.for_day(self.insight_cache, before, ("NFO", "BFO"))
                tokens |= set(resolve_ids(universe, [book.get(t).instrument_id for t in legs if book.get(t)]))
        intended = {i.token for i in universe}
        return {t for t in tokens if t in intended}

    def _previous_session(self, universe, day: date) -> tuple:
        """(underlying -> close, underlying -> traded value close x volume) of the last daily bar BEFORE ``day`` from
        the stored daily bars (universe/day/<SYMBOL>.json; an index by its NSE name). A bar of ``day`` itself is never
        read, so a mid-session restart plans the same set. A missing file leaves that underlying on its median strike
        and (a stock) after the ranked ones."""
        from shared.contracts.kite_names import index_spot_name
        folder = shared.data_dirs.under(self.mia_root, shared.data_dirs.BACKTEST_DATA_DIR) / "universe" / "day"
        spot: dict = {}
        value: dict = {}
        iso = day.isoformat()
        for name in sorted({i.underlying for i in universe}):
            for candidate in (name, index_spot_name(name) or name):
                path = folder / f"{candidate.replace(' ', '_')}.json"
                try:
                    candles = [c for c in json.loads(path.read_text(encoding="utf-8")).get("candles") or []
                               if str(c[0])[:10] < iso]
                    if candles and float(candles[-1][4]) > 0:
                        spot[name] = float(candles[-1][4])
                        if len(candles[-1]) > 5 and float(candles[-1][5] or 0) > 0:
                            value[name] = float(candles[-1][4]) * float(candles[-1][5])
                        break
                except (OSError, ValueError, TypeError, IndexError, AttributeError):
                    continue
        return spot, value

    async def compact_raw(self, today: date, include_today: bool) -> dict:
        """Every raw spool day before ``today`` (and today once the stream has stopped) into its raw Parquet day, each
        resolved against that day's instrument lists; then the day's coverage record. Off the event loop."""
        if self.raw_capture is None:
            return {}
        from .instruments import IdentityBook
        from .raw_capture import compact_day, spool_days
        out = {}
        for day in await asyncio.to_thread(spool_days, self.cfg.data_root):
            if day > today or (day == today and not include_today):
                continue
            try:
                book = await asyncio.to_thread(IdentityBook.for_day, self.insight_cache, day, ("NSE", "NFO", "BFO"))
                out[day.isoformat()] = await asyncio.to_thread(compact_day, self.cfg.data_root, day, book,
                                                               self.raw_capture.spool)
            except Exception as exc:
                emit("raw_compact_failed", day=day.isoformat(), error=type(exc).__name__)
        await asyncio.to_thread(self.raw_capture.write_coverage, time.time())
        return out

    def _storage_failed(self, exc: Exception) -> None:
        self.store_error = type(exc).__name__
        self.disabled = True
        self.universe_error = f"STORAGE_UNAVAILABLE: {type(exc).__name__}"

    def run_background(self) -> None:
        """Capture runs whenever a collector exists (it stays held while signals are DISABLED: ticks reach the spool,
        never the bar path); the session, tick and lease loops only when the engine is not disabled."""
        if self.collector is not None:
            self.tasks.append(asyncio.create_task(self._collector_task(), name="collector"))
            self.tasks.append(asyncio.create_task(self.loop_lag.run(), name="loop_lag"))   # T-2992
        if self.disabled:
            return
        self.tasks += [asyncio.create_task(self._session_loop(), name="session"),
                       asyncio.create_task(self._tick_loop(), name="ticks"),
                       asyncio.create_task(self._lease_loop(), name="leases")]

    async def _collector_task(self) -> None:
        while True:
            try:
                await self.collector.run(self.on_tick)
                return
            except asyncio.CancelledError:
                raise
            except Exception as exc:                   # the supervisor must survive a bug in one tick
                emit("collector_task_failed", error=type(exc).__name__)
                await asyncio.sleep(5)

    async def shutdown(self, budget_s: float = 3.0) -> None:
        """Graceful stop well under 5 s: stop the collector, cancel loops, close stores. Heavy work is skipped."""
        deadline = time.monotonic() + budget_s
        if self.collector is not None:
            self.collector.stop()
        for task in self.tasks:
            task.cancel()
        if self.tasks:
            await asyncio.wait(self.tasks, timeout=max(0.1, deadline - time.monotonic()))
        for task in [*self.delivery_tasks, *self.refill_tasks]:
            task.cancel()
        try:
            if self.spool is not None:
                self.spool.close()
            if self.gateway is not None:
                await asyncio.wait_for(self.gateway.aclose(), timeout=1.0)
            if self.state_store is not None:
                self.state_store.close()
        except Exception as exc:
            emit("shutdown_error", error=type(exc).__name__)

    # -- session management ---------------------------------------------------------------------------------------
    def _today(self) -> date:
        return self.now().astimezone(IST).date()

    async def _session_loop(self) -> None:
        while True:
            try:
                await self._session_tick()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                emit("session_loop_error", error=type(exc).__name__)
            await asyncio.sleep(10)

    async def _session_tick(self) -> None:
        now = self.now().astimezone(IST)
        today = now.date()
        minute = now.replace(second=0, microsecond=0)
        # sessions.watch_from / idle_after: 'HH:MM' or a schedule anchor, resolved for TODAY's era (None: fail closed,
        # no session; an unresolvable idle_after counts as passed so nothing stays open)
        watch_from, idle_after = at_time(self.cfg.sessions.watch_from, today), at_time(self.cfg.sessions.idle_after, today)
        past_idle = idle_after is None or minute >= idle_after
        if is_trading_day(today, self.calendar) and self.session_day != today and watch_from is not None \
                and minute >= watch_from and not past_idle:
            await self.start_session(today)
        if self.session_day == today and self.eod_done != today and past_idle:
            await self.end_session(today)
        # T-1551: the spool keep rule runs once a day on EVERY day (weekends and days without a session too), outside the
        # session and after this day's end of day. It used to run only inside end_session, so a day that never had one
        # (weekend ticks, engine down at the close) was never compacted and therefore never pruned.
        if getattr(self, "spool_cleaned", None) != today and getattr(self, "_mods", None) \
                and (not is_trading_day(today, self.calendar) or past_idle) \
                and not (self.session_day == today and self.eod_done != today):
            await self.clean_spool(today)
        # MVP-007: the raw day is compacted once the stream has stopped for the day (quiet market), before the 16:45
        # archive; any older spool day too (a day the engine was down at the close)
        if getattr(self, "raw_capture", None) is not None and getattr(self, "raw_compacted", None) != today \
                and past_idle and self._stream_quiet():
            self.raw_compacted = today
            await self.compact_raw(today, include_today=True)
        if getattr(self, "_warm_cred_missing", False):
            await self._maybe_rewarm(today, minute, past_idle)
        if getattr(self, "_refill_due", None) and self.auto_backfill and self.warmup["state"] == "done":
            self._run_due_refills(now)          # T-2494: retries and settled gap ends (never during the start-up replay)
        if getattr(self, "_minute_refills", None) and self.auto_backfill and self.warmup["state"] == "done":
            self._run_minute_refills(now)       # T-4045: a one-minute break's minute once Kite's candle has settled
        if getattr(self, "_index_incidents", None) is not None and self.session_day == today \
                and self.warmup["state"] == "done":
            self._watch_index_feed(now)        # T-4232: a silent index, or a series behind its ticks, is an incident
        if getattr(self, "first_bar", None) is not None and self.session_day == today and self.auto_backfill \
                and self.warmup["state"] == "done":
            self._first_bar_due(now)            # T-3593: the stocks' first bar from Kite's settled candle
        if self.session_day == today and time.monotonic() - self.last_flush >= self.cfg.data.bars_flush_minutes * 60:
            self.last_flush = time.monotonic()
            await self.flush_bars(today)
        free = await asyncio.to_thread(disk_free_mb, self.cfg.data_root)
        self.disk.update(free_mb=free, low=free is not None and free < self.cfg.data.disk.min_free_mb)

    def _stream_quiet(self) -> bool:
        """The engine's ticker is idle because the market is quiet (collector.MARKET_QUIET): no packet can still come."""
        c = self.collector
        return c is not None and getattr(c, "_reason", None) == self._mods["collector"].MARKET_QUIET

    def _credential_ready(self) -> bool:
        """True when shared Insight data reports an active Kite session."""
        if self.fetch is not None:
            return True
        try:
            import httpx
            base = os.environ.get(INSIGHT_DATA_BASE_ENV, INSIGHT_DATA_BASE_DEFAULT).rstrip("/")
            response = httpx.get(f"{base}/health", timeout=3.0)
            return response.status_code == 200 and bool(response.json().get("kite_logged_in"))
        except Exception:
            return False

    async def _maybe_rewarm(self, today: date, minute: datetime, past_idle: bool) -> None:
        """R-095 P1: warm-up ran while the Kite token was missing/expired (REST back-fill failed, session_day already
        set). Once the credential appears later in the same session, run the REST back-fill ONCE for every symbol.
        Idempotent: the flag is cleared before the run, and it only re-arms in start_session. Never logs in.
        Waits for the first closed minute after the schedule's open of ``today`` (Muhurat: 14:21, not 09:16: a re-warm
        before the open fetched nothing and cleared the flag, so a late Muhurat login never re-warmed)."""
        if not self._warm_cred_missing or self.session_day != today or self.eod_done == today:
            return
        opened = _session_open_at(today)
        if self.warmup["state"] != "done" or opened is None or minute < opened + timedelta(minutes=1) or past_idle:
            return                                              # _backfill needs at least one closed minute of the session
        # T-3864: off the event loop. It is a blocking read of market-data's /health with a 3 s timeout, asked every
        # session tick (10 s) while a late login is awaited; on the loop, a slow or restarting market-data stopped
        # every tick and every answer of this service for up to 3 s each time.
        if not await asyncio.to_thread(self._credential_ready):
            return
        self._warm_cred_missing = False
        emit("rewarm_after_late_login", day=today.isoformat())
        await self._backfill(list(self.runtimes), today, full_day=True, retry_pending=True)

    def _history_path(self, symbol: str) -> Path:
        replay = shared.data_dirs.under(self.mia_root, shared.data_dirs.BACKTEST_DATA_DIR)
        base = self.history_dir or (replay / "minute_history" / "minute")
        return base / f"{self._mods['store'].safe_symbol(symbol)}.json"

    def _sessions_needed(self) -> int:
        warm = self.cfg.warmup.bars_multiple * max(self.cfg.rules.indicators.ema)
        return math.ceil(warm / 25) + SESSIONS_MARGIN          # 25 fifteen-minute bars per session

    def _new_builders(self, rt: SymbolRuntime) -> None:
        m = self._mods
        grace = self.cfg.sessions.close_grace_seconds
        rt.builder = m["bars"].BarBuilder(rt.symbol, grace)
        rt.fut_builder = m["bars"].BarBuilder(rt.symbol + m["collector"].FUT_SUFFIX, grace) if rt.has_fut else None
        rt.pending_idx, rt.fut_vol, rt.vol_missing = {}, {}, set()

    def _prev_trading_day(self, day: date) -> date | None:
        """Previous trading day by the exchange calendar (None when it cannot be determined: fail closed)."""
        for back in range(1, 13):
            d = day - timedelta(days=back)
            if is_trading_day(d, self.calendar):
                return d
        return None

    def _prev_extra(self, symbol: str, history: list[Bar], day: date) -> list[Bar]:
        """The engine's own stored 1m bars of the previous trading day, only when the nightly history file lacks that session
        (scanner PDH/PDL and volume profile only; the indicator series are not touched)."""
        expected = self._prev_trading_day(day)
        have = {b.ts_open.astimezone(IST).date() for b in history}
        if expected is None or expected in have or self.parquet is None:
            return []
        try:
            return [b for b in self.parquet.read_bars(symbol, expected) if b.tf == "1m"]
        except Exception:
            return []

    def _build_series(self, symbol: str, history: list[Bar], today_bars: list[Bar], day: date,
                      tick_pdc: float | None, extra_prev: list[Bar] | None = None) -> "_Series":
        """Pure (thread-safe): every series of one symbol from prior-session history plus today's 1m bars."""
        m, ind = self._mods, self.cfg.rules.indicators
        k = self.cfg.warmup.bars_multiple
        s = _Series()
        s.stack = m["bars"].TimeframeStack(symbol, {"1m": 420, "5m": 120, "15m": 60, "60m": 60})
        s.ind5 = m["indicators"].IndicatorSeries("5m", tuple(ind.ema), ind.rsi, ind.atr, ind.vol_ma, k)
        # T-3100: EMA21 and EMA44 as well: S02_TREND_PULLBACK reads its 15-minute trend from them (collector/research.py),
        # and with only EMA200 here it returned None on every bar: 0 decisions in 16 live sessions, its replay had them
        s.ind15 = m["indicators"].IndicatorSeries("15m", FIFTEEN_MIN_EMAS, ind.rsi, ind.atr, ind.vol_ma, k)
        s.ind60 = m["indicators"].IndicatorSeries("60m", (), ind.rsi, ind.atr, ind.vol_ma, k)
        s.bars5 = deque(maxlen=self.cfg.rules.pullback.arm_lookback_bars + 1)
        all_1m = sorted({b.ts_open: b for b in [*history, *today_bars]}.values(), key=lambda b: b.ts_open)
        s.stack.seed(all_1m)
        for tf, series in (("5m", s.ind5), ("15m", s.ind15), ("60m", s.ind60)):
            series.seed(m["bars"].aggregate(all_1m, tf, include_partial=False))
        s.bars5.extend(s.stack.series("5m")[-s.bars5.maxlen:])
        s.today = [b for b in all_1m if b.ts_open.astimezone(IST).date() == day]
        stored = m["bars"].last_close_before(history, day)
        s.pdc, _mismatch = m["bars"].check_pdc(tick_pdc, stored, self.cfg.rules.pdc.mismatch_warn_pct)
        # scanner (R-088): previous-session PDH/PDL/close and the time-of-day volume profile from the same stored history
        pool = [*history, *extra_prev] if extra_prev else history
        scfg = self.cfg.scanner
        s.day = day
        s.levels = scanner_mod.prev_day_levels(pool, day, self._prev_trading_day(day))
        s.profile = scanner_mod.build_rvol_profile(pool, day, scfg.rvol_sessions, scfg.rvol_min_sessions)
        return s

    def _install(self, rt: SymbolRuntime, s: "_Series") -> None:
        """Swap a freshly built series in (event-loop thread). Minutes closed since the build are replayed into it
        without evaluating the rules (their 5m bars are history by now)."""
        last = s.today[-1].ts_open if s.today else None
        for b in [b for b in rt.today if last is None or b.ts_open > last]:
            s.today.append(b)
            closed = s.stack.add_1m(b)
            for x in closed.get("15m", []):
                s.ind15.push(x)
            for x in closed.get("60m", []):
                s.ind60.push(x)
            for x in closed.get("5m", []):
                s.ind5.push(x)
                s.bars5.append(x)
        rt.stack, rt.ind5, rt.ind15, rt.ind60, rt.bars5 = s.stack, s.ind5, s.ind15, s.ind60, s.bars5
        rt.today = s.today
        rt.pdc = s.pdc or rt.pdc
        rt.warm = True
        if rt.scan is not None:
            rt.scan.install(s.day, s.levels, s.profile, rt.pdc, rt.today)

    async def _overlay_index_volume(self, rt: SymbolRuntime, history: list[Bar], day: date, limiter) -> list[Bar]:
        """Indices carry no volume: overlay the FUT's REST volume on the last ``fut_history_days`` sessions."""
        rt.vol_hist_ok = False
        opened = _session_open_at(day)       # schedule open of today (None: no era, fail closed)
        if opened is None:
            return history
        start = opened - timedelta(days=self.cfg.warmup.fut_history_days + 4)
        end = opened - timedelta(minutes=1)                     # prior sessions only
        try:
            fut = await self._fetch(self.universe.volume_token[rt.symbol], rt.symbol, start, end, limiter)
        except Exception as exc:
            emit("fut_history_failed", symbol=rt.symbol, error=type(exc).__name__)
            return history
        vols = {b.ts_open: b.v for b in fut}
        rt.vol_hist_ok = bool(vols)
        return [Bar(b.symbol, b.tf, b.ts_open, b.o, b.h, b.l, b.c, vols.get(b.ts_open, 0), b.source, b.n_ticks)
                for b in history]

    def _validate_schedule(self, observed: list[dict]) -> dict:
        """Startup validation (T-360): the stored history's last bar per stock must match the session schedule of
        that day's era. Any contradiction is a HIGH operations alert (data_contradicts_schedule) shown in /health;
        it means the exchange timings changed without a new schedule era, or the data is wrong. Never auto-fixed."""
        from .bars import current_schedule
        found = current_schedule().check_observed(observed)
        self.schedule_check = {"checked": len(observed), "contradictions": len(found),
                               "symbols": sorted({c["symbol"] for c in found})[:50], "examples": found[:5],
                               "at": self.now().isoformat()}
        if found:
            emit("data_contradicts_schedule", severity="HIGH", checked=len(observed), contradictions=len(found),
                 symbols=self.schedule_check["symbols"][:20],
                 example={k: str(v) for k, v in found[0].items()})
        return self.schedule_check

    async def start_session(self, day: date) -> None:
        """Warm-up: prior-session history (thread), today's missing minutes by REST, then today's spool from the
        checkpoint (``_replay_from``). Live ticks are held (spooled, kept from the bar path) until the replay catches up."""
        self.collector.hold(self.on_held_tick)
        self.session_day = day
        self.eod_done = None
        if getattr(self, "raw_capture", None) is not None and self.raw_capture.plan_day != day.isoformat():
            try:   # MVP-004: a new day's contracts (the container normally starts fresh each trading morning)
                await asyncio.to_thread(self._plan_raw_capture, self.raw_capture, day)
            except Exception as exc:
                emit("raw_capture_plan_failed", error=type(exc).__name__)
        self._warm_cred_missing = bool(self.auto_backfill and not await asyncio.to_thread(self._credential_ready))
        self.warmup.update(state="loading history", done=0, total=len(self.runtimes), failed=0)
        sessions = self._sessions_needed()
        warm = self._mods["warmup"]
        limiter = warm.RateLimiter(self.cfg.warmup.rest_calls_per_second)
        restored = self.state_store.today_state(day.isoformat())
        for rt in self.runtimes.values():
            rt.state = restored.get(rt.symbol) or SymbolState(rt.symbol)
            rt.warm, rt.today, rt.pdc, rt.pdc_from_tick = False, [], None, False
            if rt.scan is not None:
                rt.scan.new_session(day)
            self._new_builders(rt)
        self._new_stream_stocks()
        observed: list[dict] = []
        for rt in list(self.runtimes.values()):
            seen: dict = {}
            try:
                history = await asyncio.to_thread(warm.load_minute_history, self._history_path(rt.symbol), day, sessions,
                                                  self.parquet.root if self.parquet is not None else None, seen)
                if rt.has_fut and self.auto_backfill:
                    history = await self._overlay_index_volume(rt, history, day, limiter)
                extra = await asyncio.to_thread(self._prev_extra, rt.symbol, history, day)
                series = await asyncio.to_thread(self._build_series, rt.symbol, history, [], day, None, extra)
                self._install(rt, series)
                rt.hist_sessions = _session_count(history)
                # T-360: stocks only (F&O stocks: CM_CAS). Index files carry frozen/official-close bars after the
                # continuous close by exchange design, so they are not a contradiction signal.
                if rt.kind == "STOCK" and seen:
                    observed.append({"symbol": rt.symbol, "segment": "CM_CAS", **seen})
            except Exception as exc:
                self.warmup["failed"] += 1
                emit("warmup_symbol_failed", symbol=rt.symbol, error=type(exc).__name__)
            self.warmup["done"] += 1
        self._validate_schedule(observed)
        self.warmup["state"] = "backfilling today"
        if self.auto_backfill:
            await self._backfill(list(self.runtimes), day, full_day=True)
        after = self._replay_from(day)
        self.warmup["state"] = "replaying spool"
        self.recovering = True
        try:   # T-2067: off the loop in batches; ends the hold in the step it catches up (no tick missed or doubled)
            replayed = await self.collector.recover(self.on_tick, day, after)
        finally:
            self.recovering = False
        emit("session_started", day=day.isoformat(), replayed_ticks=replayed, replay_from_seq=after)
        self.warmup["state"] = "done"
        ready = self.signal_readiness()
        if self.cfg.rules.enabled and ready["symbols"] and ready["evaluable"] < ready["symbols"]:
            # T-410: say it once per session instead of staying silently blind (such bars all end in WARMUP)
            emit("signal_warmup_short", day=day.isoformat(), symbols=ready["symbols"], evaluable=ready["evaluable"],
                 warm=ready["warm"], history_sessions=ready["history_sessions"], reason=ready["reason"])

    def _replay_from(self, day: date) -> int:
        """T-2067: the spool seq the restart replay starts after. Every tick up to the spool's ack reached the bar path
        of the previous process, and the minutes it built are closed by now and were restored by the REST back-fill,
        so only the tail after the ack is replayed. Without a complete REST restore (no back-fill, before the first
        closed minute, a symbol that failed to warm or to fill) the spool is the only source of today's bars: replay
        it all (still off the loop)."""
        opened = _session_open_at(day)
        restored = (self.auto_backfill and opened is not None
                    and self.now().astimezone(IST) >= opened + timedelta(minutes=1)
                    and all(rt.warm and not rt.gap_pending for rt in self.runtimes.values()))
        return self.collector.checkpoint(day) if restored else 0

    def on_held_tick(self, t) -> None:
        """T-2067: a live tick while the collector holds the bar path (warm-up, restart replay). It is spooled already
        and reaches ``on_tick`` through the replay; here only what never waits for warm-up: a leased contract's own
        series and the display price (T-791)."""
        contract = self.contract_symbols.get(t.symbol)
        if contract is not None:
            contract.on_tick(t)
            return
        self._note_display_tick(t)

    def _note_display_tick(self, t) -> None:
        """T-791: the newest tick price for display, kept even while warm-up holds the bar path. A replayed spool tick
        older than the price already held never moves it back."""
        rt = self.runtimes.get(t.symbol)
        if rt is not None and t.ltp and t.ltp > 0:
            at = t.ts_exchange or t.ts_recv
            if rt.last_tick is None or rt.last_tick[1] is None or at is None or at >= rt.last_tick[1]:
                rt.last_tick = (float(t.ltp), at)

    async def end_session(self, day: date) -> None:
        self.eod_done = day
        await self.flush_bars(day)
        await asyncio.to_thread(self._write_stream_stock_bars, day)
        try:
            counts = await asyncio.to_thread(self.parquet.compact_ticks, day)
            self._mods["spool"].mark_compacted(self.cfg.data_root, day)
            await asyncio.to_thread(self.parquet.prune, day)   # the spool's own clean-up: clean_spool (T-1551)
            emit("session_ended", day=day.isoformat(), tick_symbols=len(counts or {}))
        except Exception as exc:
            self.store_error = type(exc).__name__
            emit("eod_failed", error=type(exc).__name__)

    async def clean_spool(self, today: date) -> dict | None:
        """T-1551: the one owner of the spool keep rule (``data.spool_keep_days``): late-compact, prune, record."""
        self.spool_cleaned = today
        try:
            record = await asyncio.to_thread(self._mods["spool"].clean_spool, self.cfg.data_root, today,
                                             self.cfg.data.spool_keep_days, self.parquet.compact_ticks)
        except Exception as exc:
            emit("spool_clean_failed", error=type(exc).__name__)
            return None
        # T-3028: then the tick keep rule (``data.ticks_keep_sessions``), after the spool's days are compacted
        try:
            await asyncio.to_thread(self.parquet.prune_ticks_archived, today, self.cfg.data.ticks_keep_sessions)
        except Exception as exc:
            emit("ticks_prune_failed", error=type(exc).__name__)
        return record

    async def flush_bars(self, day: date) -> None:
        def write() -> None:
            for rt in self.runtimes.values():
                if rt.today:
                    self.parquet.write_bars(rt.symbol, day, list(rt.today))
            for contract in list(self.contracts.values()):   # T-1552: leased contracts' bars kept with the engine's
                self._write_contract_bars(contract, day)
        try:
            await asyncio.to_thread(write)
            self.store_error = None
        except Exception as exc:
            self.store_error = type(exc).__name__
            emit("bars_flush_failed", error=type(exc).__name__)

    # -- REST back-fill (startup and gaps) -------------------------------------------------------------------------
    async def _fetch(self, token: int, symbol: str, start: datetime, end: datetime, limiter,
                     caller: str | None = None, log_each: bool = True) -> list[Bar]:
        """``log_each=False``: no line per read (T-3860: the first-bar pass says its outcome in one line)."""
        if self.fetch is not None:
            return await self.fetch(token, symbol, start, end)
        import httpx
        base = os.environ.get(INSIGHT_DATA_BASE_ENV, INSIGHT_DATA_BASE_DEFAULT)
        async with httpx.AsyncClient(timeout=15.0) as client:
            return await self._mods["warmup"].fetch_today_minutes(client, base, "", token, symbol, start, end, None,
                                                                  **({"caller": caller} if caller else {}),
                                                                  log_each=log_each)

    # -- T-2494: refills are held, serialised per symbol, retried, and wait for the gap's last minute to settle --------
    def _spawn_refill(self, coro) -> None:
        """Run a refill in the background, holding its task: the event loop keeps only a weak reference to a task
        (https://docs.python.org/3/library/asyncio-task.html#asyncio.create_task), so a bare create_task could be
        collected mid-refill and the symbols would stay gap-open with nothing left to fill them."""
        try:
            task = asyncio.get_running_loop().create_task(coro)
        except RuntimeError:
            coro.close()
            return
        self.refill_tasks.add(task)
        task.add_done_callback(self.refill_tasks.discard)

    def _want_refill(self, symbols, day: date, start: datetime, end: datetime, attempts: int, at: datetime) -> None:
        """Ask for a later gap refill of [start, end] for ``symbols``; a symbol already waiting keeps one entry covering
        both ranges (the earlier time: a refill whose end has not settled yet is simply deferred again)."""
        for sym in symbols:
            cur = self._refill_due.get(sym)
            entry = {"day": day, "start": start, "end": end, "attempts": attempts, "at": at}
            if cur is not None and cur["day"] == day:
                entry.update(start=min(start, cur["start"]), end=max(end, cur["end"]),
                             attempts=min(attempts, cur["attempts"]), at=min(at, cur["at"]))
            self._refill_due[sym] = entry

    def _run_due_refills(self, now: datetime) -> int:
        """Session loop: start the refills whose time has come (a failed refill's retry, a gap whose last minute has
        settled); entries of an earlier day are dropped. Returns the refills started."""
        today, groups = now.date(), {}
        for sym, entry in list(self._refill_due.items()):
            if entry["day"] != today:
                del self._refill_due[sym]
                continue
            if entry["at"] > now:
                continue
            del self._refill_due[sym]
            groups.setdefault((entry["start"], entry["end"], entry["attempts"]), []).append(sym)
        for (start, end, attempts), syms in groups.items():
            self.refill_counts["retried" if attempts else "due"] += 1
            self._spawn_refill(self._backfill(syms, today, gap_start=start, gap_end=end, attempt=attempts))
        return len(groups)

    # -- T-4045: a one-minute socket break is refilled once, after its minute has settled at Kite ---------------------
    def _want_minute_refill(self, symbols, minute: datetime) -> None:
        """Queue one refill pass of ``minute`` for ``symbols`` (while the stream trades; at most MINUTE_REFILL_DAY_CAP a
        day). It runs from the session loop once Kite's candle of that minute has settled.
        T-4075 (2): "while the stream trades" is ``capture_open`` (to the F&O close), not the stocks' own session: the
        stocks' last minute (15:14 on a CAS-era day) settles after their close, so a break in it was never queued or,
        queued, never run, and that minute stayed a hole. ``minute`` is always a stock minute (``_on_gap``)."""
        if not self.auto_backfill or not symbols:
            return
        now = self.now().astimezone(IST)
        minute = minute.astimezone(IST).replace(second=0, microsecond=0)
        if not capture_open(now, self.calendar):
            return
        counts = self.minute_refill_counts
        if counts["day"] != minute.date():
            counts.update(day=minute.date(), passes=0, capped=0, refilled=0, failed=0)
        if counts["passes"] >= MINUTE_REFILL_DAY_CAP:
            counts["capped"] += 1
            if counts["capped"] == 1:          # one line a day: later breaks of the day stay holes as before
                log.warning("gap_minute_refill_capped", extra={"log_event": "gap_minute_refill_capped", "log_fields": {
                    "cap": MINUTE_REFILL_DAY_CAP, "minute": minute.strftime("%H:%M")}})
            return
        counts["passes"] += 1
        self._minute_refills.append({"day": minute.date(), "minute": minute, "symbols": list(symbols),
                                     "at": minute + timedelta(minutes=1, seconds=HISTORY_COMPLETE_GRACE_SECONDS)})

    def _run_minute_refills(self, now: datetime) -> int:
        """Session loop: start the next settled one-minute refill (one pass in flight at a time). Once the stream no
        longer trades (after the F&O close) nothing runs; a pass of an earlier day is dropped. Returns the passes
        started (0 or 1)."""
        now = now.astimezone(IST)
        self._minute_refills = [e for e in self._minute_refills if e["day"] == now.date()]
        if self._minute_refill_running or not capture_open(now, self.calendar):
            return 0
        due = next((e for e in self._minute_refills if e["at"] <= now), None)
        if due is None:
            return 0
        self._minute_refills.remove(due)
        self._minute_refill_running = True
        self._spawn_refill(self._refill_minute(due["day"], due["minute"], due["symbols"]))
        return 1

    async def _refill_minute(self, day: date, minute: datetime, symbols: list[str]) -> None:
        """One pass over ``symbols`` for ``minute`` only (no retry). Merged minutes carry Kite's label (HIST /
        HIST_BACKFILL, bars.reconcile) and their hole is healed; a stream minute that agrees with Kite is kept. A pass
        with failures is one plain line; the failed symbols keep their hole (readers use Kite history for it)."""
        refilled = failed = 0
        self._minute_refill_error = None
        try:
            limiter = self._mods["warmup"].RateLimiter(self.cfg.warmup.rest_calls_per_second)
            sessions = self._sessions_needed()
            for i, sym in enumerate(symbols):
                ok = await self._backfill_one(sym, day, minute, minute, limiter, sessions, single_minute=True)
                if ok is None:
                    continue
                refilled, failed = refilled + bool(ok), failed + (not ok)
                if ok is False and self._session_invalid:     # Kite refused the session: the rest would fail too
                    failed += sum(1 for s in symbols[i + 1:] if hasattr(self.runtimes.get(s), "stack"))
                    break
        except Exception as exc:
            self._minute_refill_error = type(exc).__name__
            failed = failed or 1
        finally:
            self._minute_refill_running = False
            counts = self.minute_refill_counts
            counts["refilled"] += refilled
            counts["failed"] += failed
            emit("gap_minute_refilled", symbols=len(symbols), refilled=refilled, failed=failed,
                 minute=minute.strftime("%H:%M"))
            if failed:
                log.error("gap_minute_refill_failed", extra={"log_event": "gap_minute_refill_failed", "log_fields": {
                    "minute": minute.strftime("%H:%M"), "failed": failed, "symbols": len(symbols),
                    "error": self._minute_refill_error or "unknown",
                    "owner_action": "check the Kite login on System; the collector is not restarted and charts use "
                                    "Kite history for that minute"}})

    async def _backfill(self, symbols: list[str], day: date, full_day: bool = False,
                        gap_start: datetime | None = None, gap_end: datetime | None = None, attempt: int = 0,
                        retry_pending: bool = False) -> None:
        """Merge Kite 1m candles of ``day`` into each symbol's series. A symbol stays gap_open (no signals) until its
        own fill succeeds. Gap recovery requests only its affected closed-minute range; startup/rewarm still requests
        the full session. Rate limited by warmup.RateLimiter; never logs in.
        T-2494: a gap refill waits until the gap's last minute has settled at Kite (its end + HISTORY_COMPLETE_GRACE):
        it used to fetch at once, leaving the reconnect minute's partial live bar unrepaired (or storing Kite's
        unsettled one), and a gap wholly in forming minutes was never refilled. A symbol that fails (or is not reached
        after a refused Kite session) is asked again after REFILL_RETRY_S; it used to stay gap-open all day.
        Late-login readiness (20 Nov 2026): ``retry_pending`` is the re-warm after a late login (``_maybe_rewarm``). It
        clears its flag before it runs, so a symbol that failed, or the symbols after a refused Kite session (the loop
        stops at the first refusal), were never asked again: they stayed gap-open until the evening. They are now asked
        again like any gap refill. The start-up fill with no login at all does not (nothing to retry against)."""
        now = self.now().astimezone(IST)
        open_at = _session_open_at(day)       # schedule open (Muhurat 14:20); None: no era
        end = now.replace(second=0, microsecond=0) - timedelta(minutes=1)
        if open_at is None or now < open_at or end < open_at:
            return                                               # before the open there is nothing to fill
        start = open_at if full_day or gap_start is None else gap_start.astimezone(IST).replace(second=0, microsecond=0)
        if not full_day and gap_end is not None:
            wanted = gap_end.astimezone(IST).replace(second=0, microsecond=0)
            settled = (now - timedelta(minutes=1, seconds=HISTORY_COMPLETE_GRACE_SECONDS)).replace(second=0, microsecond=0)
            if wanted > settled:
                self._want_refill(symbols, day, start, wanted, attempt,
                                  wanted + timedelta(minutes=1, seconds=HISTORY_COMPLETE_GRACE_SECONDS))
                self.refill_counts["deferred"] += 1
                return                                           # asked again by the session loop once settled
            end = min(end, wanted)
        if start > end:
            return
        m = self._mods
        limiter = m["warmup"].RateLimiter(self.cfg.warmup.rest_calls_per_second)
        sessions = self._sessions_needed()
        seqs = {sym: self._gap_seq.get(sym, 0) for sym in symbols}
        refilled = failed = 0
        pending = list(symbols)
        try:
            for sym in symbols:
                pending.remove(sym)
                ok = await self._backfill_one(sym, day, start, end, limiter, sessions, seqs[sym])
                if ok is None:
                    continue
                refilled, failed = refilled + bool(ok), failed + (not ok)
                if not ok:
                    pending.append(sym)
                if ok is False and self._session_invalid:
                    break
        finally:   # spec 16: one line per refill (never per symbol)
            emit("gap_refilled", symbols=len(symbols), refilled=refilled, failed=failed, full_day=full_day,
                 start=start.isoformat(), end=end.isoformat())
            if pending and (not full_day or retry_pending):   # the start-up fill's late-login retry is R-095's (_maybe_rewarm)
                wait = REFILL_RETRY_S[min(attempt, len(REFILL_RETRY_S) - 1)]
                self._want_refill(pending, day, start,
                                  gap_end.astimezone(IST).replace(second=0, microsecond=0) if gap_end is not None else end,
                                  attempt + 1, now + timedelta(seconds=wait))

    async def _backfill_one(self, sym: str, day: date, start: datetime, end: datetime, limiter, sessions,
                            seq: int | None = None, single_minute: bool = False) -> bool | None:
        """One symbol of a refill: True merged, False failed (stays gap_open), None not a runtime. T-2494: one refill of
        a symbol at a time. Two refills of one symbol used to overlap (a second gap, a retry, the startup fill): each
        built its series from the same earlier ``rt.today``, so the later install dropped the minutes the other had
        just filled, and the next flush wrote the day without them. ``seq``: the symbol's gap count when this refill
        was asked; a refill of an older gap does not reopen the gate a newer gap closed."""
        lock = self._refill_locks.get(sym)
        if lock is None:
            lock = self._refill_locks[sym] = asyncio.Lock()
        async with lock:
            return await self._backfill_one_locked(sym, day, start, end, limiter, sessions,
                                                   self._gap_seq.get(sym, 0) if seq is None else seq, single_minute)

    async def _backfill_one_locked(self, sym: str, day: date, start: datetime, end: datetime, limiter, sessions,
                                   seq: int, single_minute: bool = False) -> bool | None:
        """``single_minute`` (T-4045): a one-minute break's refill. The symbol's signal gate is the single-bar rule's
        (gap_bar5_open), so it is neither closed nor opened here, and a failure is the pass's one line, not one per
        symbol."""
        from .bars import to_ist
        m = self._mods
        self._session_invalid = False
        rt = self.runtimes.get(sym)
        if rt is None or not hasattr(rt, "stack"):
            return None
        if not single_minute:
            rt.gap_pending = True
        try:
            hist = await self._fetch(rt.token, sym, start, end, limiter)
            if rt.has_fut:
                futs = await self._fetch(self.universe.volume_token[sym], sym, start, end, limiter)
                vols = {b.ts_open: b.v for b in futs}
                hist = [Bar(b.symbol, b.tf, b.ts_open, b.o, b.h, b.l, b.c, vols.get(b.ts_open, 0), b.source, b.n_ticks)
                        for b in hist]
            # T-4045: only the asked minutes are judged; a minute outside them that the stream built whole is never
            # replaced by a candle Kite happened to return with them
            lo, hi = to_ist(start), to_ist(end)
            hist = [b for b in hist if lo <= to_ist(b.ts_open) <= hi]
            self.warmup["rest_calls"] = getattr(limiter, "calls", 0)
            rec = m["bars"].reconcile(rt.today, hist, self.cfg.reconcile.tolerance_pct,
                                      self.cfg.reconcile.volume_tolerance_pct, upto=end + timedelta(minutes=1))
            await self._merge_reconciled(rt, sym, day, rec, limiter, sessions)
            from . import bars_read
            bars_read.heal_holes(rt, start, end + timedelta(minutes=1))   # T-1176: this range now agrees with Kite
            if not single_minute and self._gap_seq.get(sym, 0) == seq and sym not in self._refill_due:   # T-2494
                rt.gap_pending = False
                if self.collector is not None:
                    self.collector.clear_gap([sym])
            self.backfills += 1
            return True
        except Exception as exc:                              # stays gap_open
            self.warmup["failed"] += 1
            if single_minute:
                self._minute_refill_error = type(exc).__name__
            else:
                emit("backfill_failed", symbol=sym, error=type(exc).__name__)
            if getattr(exc, "session_invalid", False):       # Kite 401/403 or gateway TOKEN_EXPIRED (T-763)
                emit("kite_session_invalid", where="backfill")
                self._session_invalid = True
            return False

    async def _merge_reconciled(self, rt: SymbolRuntime, sym: str, day: date, rec, limiter, sessions) -> None:
        """Kite's minutes (``rec``: bars.reconcile) into the stored day and the in-memory series of ``sym``: the gap
        refill's and the first bar's one path. Stored data and the series are corrected; published signals are not."""
        m = self._mods
        if rec.replace and self.parquet is not None:
            await asyncio.to_thread(self.parquet.replace_bars, sym, day, rec.replace)
        history = await asyncio.to_thread(m["warmup"].load_minute_history, self._history_path(sym), day, sessions,
                                          self.parquet.root if self.parquet is not None else None)
        if rt.has_fut:
            history = await self._overlay_index_volume(rt, history, day, limiter)
        extra = await asyncio.to_thread(self._prev_extra, sym, history, day)
        # T-2669: Kite's corrected minutes replace the partial live ones in memory too (later wins in the series).
        # They used to reach only the stored file, and the next flush_bars rewrote that file from the in-memory
        # partial bars: on 2 Nov every 11:03 / 11:04 bar stayed a partial TICKS bar (11:04: 2-5 ticks).
        series = await asyncio.to_thread(self._build_series, sym, history,
                                         [*rt.today, *rec.backfill, *rec.replace], day, rt.pdc, extra)
        self._install(rt, series)
        rt.hist_sessions = _session_count(history)

    # -- T-3593: every stock's first bar from Kite's settled candle (collector/first_bar.py) --------------------------
    def _first_bar_due(self, now: datetime) -> None:
        """Session loop: once today's first bar is final at Kite (shared.session.first_bar_final_at), read it for every
        stock still provisional whose retry time has come; one pass in flight at a time."""
        import shared.session
        from . import first_bar
        day = now.astimezone(IST).date()
        fb = self.first_bar
        if fb["day"] != day:
            fb.update(day=day, by_symbol={}, running=False)
            self._sent_today = {k: n for k, n in self._sent_today.items() if k[0] == day.isoformat()}
        opened = _session_open_at(day)
        if opened is None or fb["running"] or now < shared.session.first_bar_final_at(opened):
            return
        due = [sym for sym, rt in self.runtimes.items() if getattr(rt, "kind", None) == first_bar.STOCK
               and hasattr(rt, "stack") and first_bar.wanted(fb["by_symbol"].get(sym), now)]
        if due:
            fb["running"] = True
            self._spawn_refill(self._settle_first_bars(due, day, opened))

    async def _settle_first_bars(self, symbols: list[str], day: date, opened: datetime) -> None:
        settled = moved = failed = 0
        missed: list[str] = []
        try:
            limiter = self._mods["warmup"].RateLimiter(self.cfg.warmup.rest_calls_per_second)
            sessions = self._sessions_needed()
            for sym in symbols:
                if self.first_bar["day"] != day:
                    return
                ok = await self._settle_first_bar(sym, day, opened, limiter, sessions)
                if ok:
                    settled += 1
                    moved += bool((self.first_bar["by_symbol"].get(sym) or {}).get("moved"))
                else:
                    failed += 1
                    missed.append(sym)
                    if self._session_invalid:
                        break
        finally:
            self.first_bar["running"] = False
            not_tried = len(symbols) - settled - failed     # the pass stopped early (Kite session refused, a new day)
            if not failed and not not_tried:
                emit("first_bar_settled", symbols=len(symbols), settled=settled, moved=moved, failed=failed)
            else:   # T-3860: a failed pass is degraded data (opening ranges stay provisional): one WARN line with counts
                from . import first_bar
                counts = first_bar.pass_summary([self.first_bar["by_symbol"].get(s) for s in missed])
                retry = {} if counts["given_up"] >= failed + not_tried else {"retry_in_s": int(first_bar.RETRY_S)}
                log.warning("first_bar_not_settled", extra={"log_event": "first_bar_not_settled", "log_fields": {
                    "stocks_still_provisional": failed + not_tried, "of": len(symbols), "settled": settled,
                    "not_tried": not_tried, "session_invalid": bool(self._session_invalid),
                    "reasons": counts["reasons"], "no_kite_candle": counts["no_candle"],
                    "read_failed": counts["read_failed"], "provisional_all_day": counts["given_up"], **retry}})

    async def _settle_first_bar(self, sym: str, day: date, opened: datetime, limiter, sessions) -> bool:
        """One stock: Kite's candle of the first minute in place of the tick-built one (in memory and stored), its
        record kept. False: no candle yet or the read failed (asked again later, up to first_bar.ATTEMPTS)."""
        from . import first_bar
        from .bars import to_ist
        lock = self._refill_locks.get(sym)
        if lock is None:
            lock = self._refill_locks[sym] = asyncio.Lock()
        attempts = int((self.first_bar["by_symbol"].get(sym) or {}).get("attempts") or 0) + 1
        async with lock:
            rt = self.runtimes.get(sym)
            if rt is None or not hasattr(rt, "stack"):
                return False
            self._session_invalid = False
            try:
                # T-3860: [open, open + 59 s], never [open, open] (first_bar.read_window: Kite gave no candle for it)
                start, end = first_bar.read_window(opened)
                hist = await self._fetch(rt.token, sym, start, end, limiter, caller=first_bar.FIRST_BAR_CALLER,
                                         log_each=False)
                kite = next((b for b in hist if to_ist(b.ts_open) == opened), None)
                if kite is None:
                    raise LookupError("no Kite candle for the first minute yet")
                live = next((b for b in rt.today if to_ist(b.ts_open) == opened), None)
                rec = self._mods["bars"].reconcile(rt.today, [kite], self.cfg.reconcile.tolerance_pct,
                                                   self.cfg.reconcile.volume_tolerance_pct,
                                                   upto=opened + timedelta(minutes=1))
                if rec.replace or rec.backfill:
                    await self._merge_reconciled(rt, sym, day, rec, limiter, sessions)
                record, ok = first_bar.settle(live, kite, self.now(), self._sent_today.get((day.isoformat(), sym), 0)), True
            except Exception as exc:                  # stays provisional, said; asked again after RETRY_S
                if getattr(exc, "session_invalid", False):
                    self._session_invalid = True
                record, ok = first_bar.pending(attempts, type(exc).__name__, self.now()), False
            self.first_bar["by_symbol"][sym] = record
            if rt.scan is not None:
                rt.scan.first_bar = record
            return ok

    def first_bar_record(self, sym: str) -> dict | None:
        """Today's first-bar record of ``sym`` (None: not read yet today, provisional)."""
        fb = self.first_bar
        return fb["by_symbol"].get(sym) if fb.get("day") == self.now().astimezone(IST).date() else None

    def _on_gap(self, event) -> None:
        emit("gap_detected", symbols=len(event.symbols), minutes=len(event.minutes), seconds=round(event.seconds, 1),
             cause=getattr(event, "cause", "ws_outage"))
        event = self._gap_contracts(event)
        if event is None:
            return
        # T-4046: the event's minutes are the stream's (any segment in session). The engine's stocks and indexes are
        # touched only by the minutes of their own continuous session: a break after the stocks' close (the closing
        # auction, 15:15 on a CAS-era day) while futures and options trade leaves their bars whole, so no hole, no
        # signal gate and no refill for them (with no minute the refill used to ask for the whole day of every symbol).
        from dataclasses import replace
        from .bars import in_session as stock_minute
        own = tuple(m for m in event.minutes if stock_minute(m.astimezone(IST)))
        if event.minutes and not own:
            if self.collector is not None:
                self.collector.clear_gap(list(event.symbols))
            return
        if len(own) != len(event.minutes):
            event = replace(event, minutes=own)
        # T-1176: until a refill makes them whole, these minutes are missing or partial in the served 1m series. A
        # socket outage hits every subscribed symbol (event.symbols lists only those that had ticked); a queue
        # overflow only the listed ones.
        hit = list(event.symbols) if getattr(event, "cause", "ws_outage") == "queue_overflow" else list(self.runtimes)
        if event.minutes:
            from . import bars_read
            first, last = min(event.minutes), max(event.minutes) + timedelta(minutes=1)
            for sym in hit:
                rt = self.runtimes.get(sym)
                if rt is not None:
                    bars_read.mark_hole(rt, first, last)
        for sym in event.symbols:
            self._gap_seq[sym] = self._gap_seq.get(sym, 0) + 1     # T-2494: an older refill no longer clears this one
            rt = self.runtimes.get(sym)
            if rt is not None:
                rt.gap_pending = True
                rt.gap_bar5_open = None
        if len(event.minutes) == 1 and getattr(event, "cause", "ws_outage") != "queue_overflow":
            # T-1174: ticks dropped by a full queue are lost from the bar itself, so even one minute is refilled.
            # A short outage wholly inside one 1m candle needs no 219-symbol, full-session REST refill. Keep each
            # affected strategy gated through the containing 5m close, while fresh per-symbol ticks/scanner prices
            # can resume immediately. The incomplete 5m candle is never evaluated as a signal.
            minute = event.minutes[0].astimezone(IST)
            from .bars import tf_open
            gap_bar5_open = tf_open(minute, "5m")          # T-3248: the 5m bucket on the collector's grid
            for sym in event.symbols:
                rt = self.runtimes.get(sym)
                if rt is not None:
                    rt.gap_bar5_open = gap_bar5_open
            if self.collector is not None:
                self.collector.clear_gap(list(event.symbols))
            emit("gap_refill_skipped_single_bar", symbols=len(event.symbols), minute=minute.isoformat(),
                 resume_after=(gap_bar5_open + timedelta(minutes=5)).isoformat())
            # T-4045: the minute itself is still partial on every symbol the hole was marked on; it used to stay a
            # hole all day (covers_from past it, readers falling to Kite history). Refill it once Kite has settled it.
            self._want_minute_refill(hit, minute)
            return
        if self.auto_backfill:
            gap_start = min(event.minutes) if event.minutes else None
            gap_end = max(event.minutes) if event.minutes else None
            # T-4075 (1): every symbol the hole was marked on is refilled. A socket outage marks all of them, but
            # event.symbols lists only those that had ticked, so a symbol with no tick before the break kept its hole
            # (and Kite history as its source) for the rest of the day.
            wanted = list(dict.fromkeys([*event.symbols, *hit]))
            self._spawn_refill(self._backfill(wanted, self._today(), gap_start=gap_start, gap_end=gap_end))

    # -- stream-only stocks (T-3050) ----------------------------------------------------------------------------------
    def _new_stream_stocks(self) -> None:
        """A fresh bars-only series per session day (today's bars are all they hold). Ticks reach them like a leased
        contract's: from the first one, also while warm-up holds the bar path; a replay never feeds them."""
        from .leases import StreamIndexRuntime, StreamStockRuntime
        for rt in self.stream_stocks.values():
            self.contract_symbols.pop(rt.symbol, None)
        self.stream_stocks = {}
        grace, backfill = self.cfg.sessions.close_grace_seconds, bool(self.auto_backfill)
        epoch = self.now().timestamp()
        # T-3709: the index spots outside the engine universe follow the same bars-only path (their own INDEX session)
        for kind, members in ((StreamIndexRuntime, getattr(self.universe, "stream_indices", None) or {}),
                              (StreamStockRuntime, self.universe.stream_stocks)):
            for symbol, token in members.items():
                rt = kind(token, symbol, grace, epoch, backfill)
                self.stream_stocks[int(token)] = rt
                self.contract_symbols[symbol] = rt

    def _write_stream_stock_bars(self, day: date) -> None:
        """At the close only: some 490 more files every ``bars_flush_minutes`` would add disk work to a live session
        for nothing (their ticks are already in the spool)."""
        for rt in list(self.stream_stocks.values()):
            self._write_contract_bars(rt, day)

    def _bars_only(self) -> list:
        """Every series that follows the leased-contract path: the leases and the stream-only stocks."""
        return [*self.contracts.values(), *self.stream_stocks.values()]

    # -- leased option contracts (T-1552 / T-1553 stage 3) -----------------------------------------------------------
    def lease_contracts(self, contracts: dict, ttl_s: float | None = None, tier: str = "C") -> dict:
        """``POST /leases``: lease ``{token: tradingsymbol}`` into the stream (renewal = the same call again). A started
        lease gets a ContractRuntime (FO-session 1m builder); its ticks are spooled (tick tape) by the collector."""
        from .leases import ContractRuntime
        result = self.collector.lease_bars(contracts, ttl_s, tier)
        now = self.collector._clock()
        lcfg = self.cfg.leases
        for token in result["started"]:
            symbol = self.collector._bar_symbol[token]
            stale = self.contracts.pop(token, None)
            if stale is not None:
                self.contract_symbols.pop(stale.symbol, None)
            rt = ContractRuntime(token, symbol, tier, now, self.cfg.sessions.close_grace_seconds,
                                 lcfg.backfill_sessions, bool(lcfg.backfill and self.auto_backfill))
            self.contracts[token] = rt
            self.contract_symbols[symbol] = rt
            self.collector.clear_gap([symbol])      # a gap of an earlier lease of this contract is not this series'
            self.lease_counts["started"] += 1
        return {"started": result["started"], "renewed": result["renewed"],
                "refused": {str(k): v for k, v in result["refused"].items()},
                "leased": len(self.contracts), "cap": self.collector.bar_lease_max,
                "ttl_s": min(float(ttl_s if ttl_s is not None else lcfg.ttl_s), lcfg.max_ttl_s)}

    def _on_bar_lease_end(self, token: int, symbol: str, reason: str) -> None:
        rt = self.contracts.pop(int(token), None)
        if rt is None:
            return
        self.contract_symbols.pop(rt.symbol, None)
        self.lease_counts["ended"] += 1
        if self.parquet is None:
            return
        day = self._today()
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:                   # no loop (tests calling the collector directly): write inline
            self._write_contract_bars(rt, day)
            return
        self._track_delivery(loop.create_task(asyncio.to_thread(self._write_contract_bars, rt, day)), "contract_bars")

    def _write_contract_bars(self, rt, day: date) -> None:
        bars = [b for b in rt.stack.series("1m") if b.ts_open.astimezone(IST).date() == day]
        if not bars or self.parquet is None:
            return
        try:
            label = getattr(rt, "volume_source", None)   # T-3709: a stream-only index's own (zero) volume
            if label:
                self.parquet.write_bars(rt.symbol, day, bars, volume_source=label)
            else:
                self.parquet.write_bars(rt.symbol, day, bars)
        except Exception as exc:
            emit("contract_bars_flush_failed", symbol=rt.symbol, error=type(exc).__name__)

    def _gap_contracts(self, event):
        """T-1552: a WebSocket outage touches every leased contract, a queue overflow the listed ones: their minutes
        become a hole (covers_from moves past it; no REST refill: a stream read reaching into it falls through to
        history). Returns the event without contract symbols (None when only contracts were in it)."""
        from dataclasses import replace
        from . import bars_read
        cause = getattr(event, "cause", "ws_outage")
        mine = [c for c in self._bars_only() if cause != "queue_overflow" or c.symbol in event.symbols]
        # T-4046: each series by the minutes of ITS segment's session (a contract: FO, to the F&O close; a stream stock
        # or index: its own). They used to be the stocks' minutes for all, so a break after the stocks' close marked
        # no hole on any contract although its minutes were partial.
        from .bars import in_session
        spans: dict = {}
        for c in mine:
            segment = getattr(c, "segment", "FO")
            if segment not in spans:
                own = [m for m in event.minutes if in_session(m.astimezone(IST), segment)]
                spans[segment] = (min(own), max(own) + timedelta(minutes=1)) if own else None
            if spans[segment] is not None:
                bars_read.mark_hole(c, *spans[segment])
        contract_syms = [s for s in event.symbols if s not in self.runtimes and s not in self.fut_symbols]
        if contract_syms and self.collector is not None:
            self.collector.clear_gap(contract_syms)
        if not contract_syms:
            return event
        rest = tuple(s for s in event.symbols if s not in contract_syms)
        if not rest and cause == "queue_overflow":
            return None
        return replace(event, symbols=rest)

    async def _fetch_contract(self, token: int, symbol: str, start: datetime, end: datetime,
                              segment: str = "FO") -> list[Bar]:
        if self.fetch is not None:
            return await self.fetch(token, symbol, start, end)
        import httpx
        base = os.environ.get(INSIGHT_DATA_BASE_ENV, INSIGHT_DATA_BASE_DEFAULT)
        async with httpx.AsyncClient(timeout=15.0) as client:
            return await self._mods["warmup"].fetch_today_minutes(client, base, "", token, symbol, start, end, None,
                                                                  segment=segment)

    async def backfill_contracts(self) -> int:
        """Once per lease: the closed minutes before its stream started, from market-data (its day cache). Paced by
        the engine's own spacing; a failure keeps the hole (fail closed) and is retried later (T-2892: leases.BACKFILL_RETRY_S,
        at most BACKFILL_ATTEMPTS calls per lease). Runs on the lease loop's own task, never on the tick path. Returns how
        many back-fills ran."""
        now = self.now()
        grace = self.cfg.sessions.close_grace_seconds
        due = [c for c in self._bars_only() if c.backfill_due(now, grace)]
        if not due:
            return 0
        limiter = self._mods["warmup"].RateLimiter(self.cfg.warmup.rest_calls_per_second)
        ran = failed = 0
        for c in due:
            first = c.stream_from.date()
            for _ in range(c.sessions - 1):
                first = self._prev_trading_day(first) or first
            start, end = c.backfill_window(first)
            c.backfill = "running"
            await limiter.acquire()
            ran += 1
            self.lease_counts["backfills"] += 1
            try:
                bars = await self._fetch_contract(c.token, c.symbol, start, end, c.segment)
            except Exception as exc:
                failed += 1
                self.lease_counts["backfill_failed"] += 1
                emit("contract_backfill_failed", symbol=c.symbol, error=type(exc).__name__)
                if getattr(exc, "session_invalid", False):
                    emit("kite_session_invalid", where="contract_backfill")
                    c.backfill_failed(now)            # not this contract's fault: tried again later, no attempt used
                    break
                c.backfill_attempts += 1
                c.backfill_failed(now)                # T-2892: the hole stays (fail closed) and is retried later
                continue
            c.backfill_attempts += 1
            if self.contracts.get(c.token) is c or self.stream_stocks.get(c.token) is c:      # still leased / same day
                self.lease_counts["backfill_bars"] += c.merge_backfill(bars, start)
        for c in due:                                 # a round cut short by an invalid session: try again later
            if c.backfill == "running":
                c.backfill = "waiting"
        emit("contract_backfill", ran=ran, failed=failed)   # spec 16: one line per round
        return ran

    async def _lease_loop(self) -> None:
        while True:
            try:
                if self.contracts or self.stream_stocks:
                    await self.backfill_contracts()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                emit("lease_loop_error", error=type(exc).__name__)
            await asyncio.sleep(1.0)

    def lease_summary(self) -> dict:
        c = self.collector
        states: dict = {}
        for rt in self.contracts.values():
            states[rt.backfill] = states.get(rt.backfill, 0) + 1
        return {"leased": len(self.contracts), "cap": c.bar_lease_max if c is not None else 0,
                "enabled": bool(self.cfg.leases.enabled), "backfill_states": states, **self.lease_counts}

    def leases_view(self) -> dict:
        base = self.collector.bar_lease_view() if self.collector is not None else {"leases": []}
        return {**base, "contracts": [rt.view() for rt in self.contracts.values()], "summary": self.lease_summary()}

    # -- tick path ------------------------------------------------------------------------------------------------
    def on_tick(self, t) -> None:
        contract = self.contract_symbols.get(t.symbol)
        if contract is not None:              # T-1552: a leased option contract (spooled already: the tick tape)
            if not self.recovering:            # a replayed spool tick belongs to an earlier lease, never this series
                contract.on_tick(t)
            return
        self._note_display_tick(t)
        if t.ts_exchange is not None:
            self.skews.append((t.ts_recv - t.ts_exchange).total_seconds())
        sym = self.fut_symbols.get(t.symbol)
        if sym is not None:
            rt = self.runtimes.get(sym)
            if rt is not None and getattr(rt, "fut_builder", None) is not None:
                for bar in rt.fut_builder.on_tick(t):
                    rt.fut_vol[bar.ts_open] = bar.v
                self._release_join(rt)
            return
        rt = self.runtimes.get(t.symbol)
        if rt is None or not rt.warm:
            return
        tick_local = (t.ts_exchange or t.ts_recv).astimezone(IST)
        # T-1299: no time-string parse per tick; T-492: the open is the schedule's (session_window is cached per day).
        # No schedule era for the day: no open is known, so no tick close is latched (fail closed).
        window = self._mods["bars"].session_window(tick_local.date())
        tick_before_open = window is None or tick_local.time() < window[0]
        if not tick_before_open and not rt.pdc_from_tick and t.prev_close and t.prev_close > 0:
            # The pre-open Kite snapshot can carry a stale close; only latch a tick close from the continuous session.
            rt.pdc_from_tick = True
            stored = rt.scan.levels.get("close") if rt.scan is not None else None
            rt.pdc, _mismatch = self._mods["bars"].check_pdc(t.prev_close, stored, self.cfg.rules.pdc.mismatch_warn_pct)
            if _mismatch is not None:
                # T-1993 (live 26 Oct 10:33: 106 WARN at one start, NIFTY 50 22600.0 vs 22517.0): an expected
                # difference, not a data fault. The tick's prev_close is the official close; the stored value is the
                # last 1-minute bar's close, which is not: since 3 Aug 2026 a CAS stock closes at the closing-auction
                # price and the index is computed from those closes, frozen 15:15-15:35 (config/session_schedule.yaml
                # era NSE-CAS-2026-08: NSE/CMTR/74466, NSE/CMTR/73362 sec. 6.5). The tick value is kept; INFO only.
                log.info("pdc_mismatch", extra={"log_event": "pdc_mismatch", "log_fields": {
                    "symbol": t.symbol, "tick_pdc": t.prev_close, "stored_close": stored,
                    "mismatch_pct": _mismatch, "compared_with": "last 1-minute close (not the official close)",
                }})
        elif not tick_before_open and rt.pdc is None and t.prev_close:
            rt.pdc = t.prev_close
        if rt.scan is not None:
            rt.scan.pdc = rt.pdc
            rt.scan.on_tick(t.ltp, t.ts_recv.timestamp(), t.ts_exchange or t.ts_recv)
        for bar in rt.builder.on_tick(t):
            self._on_1m(rt, bar)

    def _on_1m(self, rt: SymbolRuntime, bar: Bar) -> None:
        if rt.has_fut:
            rt.pending_idx[bar.ts_open] = (bar, time.monotonic())
            self._release_join(rt)
        else:
            self._release_1m(rt, bar)

    def _release_join(self, rt: SymbolRuntime, force_wait: bool = False) -> None:
        """Index minutes wait for their FUT volume (ticks of both arrive independently)."""
        for ts in sorted(rt.pending_idx):
            bar, queued = rt.pending_idx[ts]
            if ts in rt.fut_vol:
                bar = Bar(bar.symbol, bar.tf, bar.ts_open, bar.o, bar.h, bar.l, bar.c, rt.fut_vol[ts], bar.source, bar.n_ticks)
            elif time.monotonic() - queued < INDEX_JOIN_WAIT_S:
                break                                       # keep order: do not release later minutes first
            else:
                rt.vol_missing.add(ts)
            del rt.pending_idx[ts]
            self._release_1m(rt, bar)

    def _release_1m(self, rt: SymbolRuntime, bar: Bar) -> None:
        if rt.today and bar.ts_open <= rt.today[-1].ts_open:
            # T-281: a minute the installed series already holds (REST back-fill / warm-up) re-built from the replayed spool after a
            # mid-session restart. The stack and the scanner already ignore it; keeping it here duplicated the minute in rt.today
            # (parquet flush, VWAP, relative volume). The installed (Kite) bar stays authoritative.
            rt.dup_minutes += 1
            return
        rt.today.append(bar)
        rt.last_close = bar.c
        if self.minute_counts is not None:   # T-2457: one closed 1-minute bar in its minute (counting only)
            self.minute_counts.add(bar.ts_open, "bars")
        if rt.scan is not None:
            rt.scan.on_1m(bar)
        self._dispatch(rt, rt.stack.add_1m(bar))

    def _dispatch(self, rt: SymbolRuntime, closed: dict) -> None:
        for b in closed.get("15m", []):
            rt.ind15.push(b)
        for b in closed.get("60m", []):
            rt.ind60.push(b)
        for b in closed.get("5m", []):
            self._on_5m(rt, b)

    def _volume_known(self, rt: SymbolRuntime, bar5: Bar) -> bool:
        if rt.kind == "INDEX" and not rt.has_fut:
            return False
        return rt.vol_hist_ok and not any(bar5.ts_open + timedelta(minutes=i) in rt.vol_missing for i in range(5))

    def _emit_allowed(self, rt: SymbolRuntime, close: datetime) -> bool:
        age_min = (self.now() - close).total_seconds() / 60
        skew = statistics.median(self.skews) if len(self.skews) >= 20 else None
        gap = rt.gap_pending or (self.collector is not None and rt.symbol in self.collector.gap_open_symbols)
        # T-281: while the spool is replayed after a restart an old trigger is NOT dropped here: it goes to the gateway, which refuses to
        # send anything older than gateway.max_signal_age_min and stores it as STALE (evidence of the missed signal, never delivered).
        fresh = age_min <= self.cfg.gateway.max_signal_age_min or self.recovering
        return (not self.disabled and self.warmup["state"] == "done" or self.recovering) and not self.disk["low"] \
            and not gap and not clock_skew_alarm(skew, self.cfg) \
            and fresh and rt.warm

    def _finish_single_bar_gap(self, rt: SymbolRuntime, bar5: Bar) -> None:
        """After evaluating the incomplete 5m close as gap-open, resume that symbol on its next bar."""
        if rt.gap_bar5_open is not None and bar5.ts_open == rt.gap_bar5_open:
            rt.gap_bar5_open = None
            rt.gap_pending = False
            emit("gap_suppression_cleared", symbol=rt.symbol, bar=bar5.ts_open.isoformat())

    def _prefilter(self, rt: SymbolRuntime, bar5: Bar) -> dict | None:
        """T-312: the price-action pre-filter of this CLOSED 5m bar (change vs PDC, tags from closed bars only)."""
        if rt.scan is None:
            return None
        tr, lv = rt.scan.tracker, rt.scan.levels
        tags = scanner_mod.tags_for(tr, price=bar5.c, pdh=lv.get("pdh"), pdl=lv.get("pdl"))
        known = lv.get("pdh") is not None or tr.orb_formed
        return scanner_mod.prefilter_for(self.cfg.scanner, price=bar5.c, pdc=rt.pdc, tags=tags, tags_known=known)

    def _on_5m(self, rt: SymbolRuntime, bar5: Bar) -> None:
        snap = rt.ind5.push(bar5)
        prev = rt.bars5[-1] if rt.bars5 else None
        rt.bars5.append(bar5)
        close = bar5.ts_open + timedelta(minutes=5)
        n = self.cfg.rules.pullback.arm_lookback_bars + 1
        snaps = rt.ind5.snapshots(n)
        s15, s60 = rt.ind15.snapshots(1), rt.ind60.snapshots(1)
        gap = rt.gap_pending or (self.collector is not None and rt.symbol in self.collector.gap_open_symbols)
        if rt.scan is not None:
            rt.scan.on_5m(bar5)
        ctx = MarketContext(symbol=rt.symbol, ts_close=close, bar5=bar5, prev5=prev, snaps5=snaps,
                            snap15=s15[-1] if s15 else None, snap60=s60[-1] if s60 else None, pdc=rt.pdc,
                            bars5=tuple(rt.bars5), gap_open=gap, volume_known=self._volume_known(rt, bar5),
                            prefilter=self._prefilter(rt, bar5))
        if self.research is not None:   # strategy_lab: independent of rules.enabled, always observe-only
            research_signals = self.research.on_5m(ctx, rt.kind, rt.token, rt.ind5.snapshots(12), s15[-1] if s15 else None,
                                                   close, self._emit_allowed(rt, close))
            for rsig in research_signals:
                self._track_delivery(asyncio.get_running_loop().create_task(self._deliver(rsig)), "research_signal")
        if not self.cfg.rules.enabled:
            # T-634: keep live collection and descriptive indicators, but never evaluate the unvalidated EMA44 family.
            rt.state = SymbolState(rt.symbol, session=close.date().isoformat(), reason="UNVALIDATED_STRATEGY_DISABLED")
            self._finish_single_bar_gap(rt, bar5)
            return
        emit_ok = self._emit_allowed(rt, close)
        new_state, transitions, sig = self._mods["state"].step(rt.state, ctx, self.cfg, emit=emit_ok, token=rt.token)
        rt.state = new_state
        try:
            self.state_store.record(transitions)
        except Exception as exc:
            self.store_error = type(exc).__name__
        if sig is not None and not self.state_store.has_signal(sig.signal_id):
            self._track_delivery(asyncio.get_running_loop().create_task(self._deliver(sig)), "signal")
        self._finish_single_bar_gap(rt, bar5)

    def _track_delivery(self, task: asyncio.Task, what: str) -> None:
        """T-3510: hold a delivery / bar-write task until it ends; one that raised is counted (health consumer_errors
        delivery) and logged through the one telemetry path. A cancelled task (shutdown) is not a failure."""
        self.delivery_tasks.add(task)
        task.add_done_callback(lambda done: self._delivery_done(done, what))

    def _delivery_done(self, task: asyncio.Task, what: str) -> None:
        self.delivery_tasks.discard(task)
        if task.cancelled() or task.exception() is None:
            return
        self.delivery_failures += 1
        log.error("delivery_task_failed", extra={"log_event": "delivery_task_failed", "log_fields": {
            "what": what, "error": type(task.exception()).__name__, "count": self.delivery_failures}})

    async def _deliver(self, sig: Signal) -> None:
        if getattr(self.runtimes.get(sig.symbol), "kind", None) == "STOCK":   # T-3593: the first bar its levels rest on
            from . import first_bar
            sig = first_bar.label_signal(sig, self.first_bar_record(sig.symbol))
            key = (sig.session, sig.symbol)
            self._sent_today[key] = self._sent_today.get(key, 0) + 1
        result = await self.gateway.deliver(sig)
        emit("signal_delivered", symbol=sig.symbol, side=sig.side, delivery=result.get("delivery"))

    async def _tick_loop(self) -> None:
        """Flush quiet minutes/buckets so a bar closes without waiting for the next tick (design 3.5). Review 26 Oct #2:
        a strategy/scanner exception raised from a flushed close is counted and logged (once a minute) and the loop goes
        on; it used to end the loop for the rest of the day (quiet minutes never closed again)."""
        while True:
            now = self.now().astimezone(IST)
            try:
                if self._closer_open(now):
                    await self._flush_quiet(now)
            except Exception as exc:
                self.tick_loop_errors += 1
                if time.monotonic() - self._tick_loop_logged >= 60:
                    self._tick_loop_logged = time.monotonic()
                    log.error("tick_loop_error", exc_info=True, extra={"log_event": "tick_loop_error", "log_fields": {
                        "error": type(exc).__name__, "count": self.tick_loop_errors}})
            await asyncio.sleep(TICK_LOOP_S)

    def _closer_open(self, now: datetime) -> bool:
        """Quiet minutes may be closed now: the closer's hours, and warm-up not holding the bar path (a restart's spool
        replay builds its own bars from old ticks; closing them by wall time would cut them short)."""
        return closer_active(now, self.calendar) and self.warmup["state"] in ("done", "backfilling today")

    async def _flush_quiet(self, now: datetime) -> None:
        """T-3864: one symbol at a time, in slices (loop_slice): the quiet symbols' closes of a 5-minute boundary used to
        run in one step, and every read of this service waited behind them. A symbol's close stays whole; ``now`` is the
        same for the whole pass. After every pause the closer's gate is asked again (review 17 Nov): warm-up may have
        moved to the spool replay meanwhile, whose replayed bars this pass must not close by wall time."""
        pause = loop_slice.Slicer()
        for rt in list(self.runtimes.values()):     # a stream stock added during a pause is flushed on the next pass
            if await pause.maybe() and not self._closer_open(now):
                return
            if getattr(rt, "builder", None) is None:
                continue
            for bar in rt.builder.flush(now):
                self._on_1m(rt, bar)
            if rt.has_fut:
                for bar in rt.fut_builder.flush(now):
                    rt.fut_vol[bar.ts_open] = bar.v
                self._release_join(rt)
            self._dispatch(rt, rt.stack.flush(now, self.cfg.sessions.close_grace_seconds))
        if await pause.maybe() and not self._closer_open(now):
            return
        for contract in self._bars_only():   # T-1552: quiet minutes of leased contracts close too
            contract.flush(now)

    # -- reporting ------------------------------------------------------------------------------------------------
    def signal_readiness(self) -> dict:
        """T-410: can the indicators support the strategy? ``state.step`` returns WARMUP (no transition, no signal, nothing stored)
        for any bar whose 5m / 15m / 60m snapshot is not warm, so a short history makes the engine blind while /health
        stays READY. This reports, per timeframe, how many symbols are warm on their latest CLOSED snapshot, the bars
        each needs, and the prior sessions of history loaded vs needed. Display only: no threshold is changed here."""
        tfs = (("5m", "ind5"), ("15m", "ind15"), ("60m", "ind60"))
        warm = {tf: 0 for tf, _ in tfs}
        need: dict = {tf: None for tf, _ in tfs}
        evaluable = 0
        sessions: list[int] = []
        for rt in self.runtimes.values():
            ok_all = True
            for tf, attr in tfs:
                series = getattr(rt, attr, None)
                if series is None:
                    ok_all = False
                    continue
                need[tf] = series.warm_bars
                snap = series.snapshots(1)
                if snap and snap[-1].warm:
                    warm[tf] += 1
                else:
                    ok_all = False
            evaluable += ok_all
            if rt.hist_sessions is not None:
                sessions.append(rt.hist_sessions)
        n = len(self.runtimes)
        hist = {"min": min(sessions) if sessions else None,
                "median": statistics.median(sessions) if sessions else None,
                "needed": self._sessions_needed()}
        strategy_enabled = bool(self.cfg.rules.enabled)
        reason = None
        if not strategy_enabled:
            reason = "UNVALIDATED_STRATEGY_DISABLED"
        elif n and evaluable == 0:
            cold = [f"{tf} needs {need[tf]} bars" for tf, _ in tfs if warm[tf] < n and need[tf] is not None]
            reason = ("WARMUP: no symbol has every indicator warm"
                      + (f" ({'; '.join(cold)})" if cold else "")
                      + (f"; history holds {hist['min']} prior sessions, about {hist['needed']} needed" if sessions
                         else "; no session warmed yet"))
        return {"symbols": n, "evaluable": evaluable, "warm": warm, "bars_needed": need, "history_sessions": hist,
                "signals_possible": strategy_enabled and evaluable > 0, "strategy_enabled": strategy_enabled, "reason": reason}

    def signals_today(self) -> list[dict]:
        if self.state_store is None:
            return []
        return self.state_store.signals(self._today().isoformat())

    def _builders(self):
        """T-3375: every live 1-minute bar builder (universe symbols and their futures, leased contracts, stream stocks)."""
        for rt in self.runtimes.values():
            yield getattr(rt, "builder", None)
            yield getattr(rt, "fut_builder", None)
        for rt in (*self.contracts.values(), *self.stream_stocks.values()):
            yield getattr(rt, "builder", None)

    # -- T-4232: every index spot judged in its own session; a silent one is an incident and is refilled -----------------
    def _index_rows(self) -> list[dict]:
        """The facts ``index_feed.view`` judges, per recorded index spot (the engine's three and the stream-only six):
        today's newest tick (live packets only) and the open of today's newest closed 1-minute bar."""
        today = self._today()
        live = getattr(self.collector, "_live_ticks", None) or {}
        rows = []
        for spot in index_feed.SPOTS:
            engine_rt = self.runtimes.get(spot)
            rt = engine_rt if engine_rt is not None else self.contract_symbols.get(spot)
            if rt is None:
                continue                        # not part of this machine's universe: nothing to judge
            tick = live.get(spot)
            at = tick.ts_recv if tick is not None and tick.ts_recv.astimezone(IST).date() == today else None
            series = rt.today if engine_rt is not None else rt.stack.series("1m")
            bar = next((b for b in reversed(series) if b.ts_open.astimezone(IST).date() == today), None)
            rows.append({"symbol": spot, "last_tick_at": at, "last_bar_open": bar.ts_open if bar is not None else None})
        return rows

    def index_feed_view(self, now: datetime) -> dict:
        """The ``index_feed`` block of /health: each index's verdict (last tick time, silence, series end), the day's
        counts and the incidents still open."""
        counts = dict(self.index_feed_counts)
        counts["day"] = counts["day"].isoformat() if counts["day"] is not None else None
        return {**index_feed.view(self._index_rows(), now), "counts": counts,
                "open": {spot: {"state": inc["state"], "since": inc["since"], "tries": inc["tries"]}
                         for spot, inc in self._index_incidents.items()}}

    def _watch_index_feed(self, now: datetime) -> None:
        """Session loop (after warm-up): an index spot silent for ``INDEX_SILENT_AFTER_S`` in its own session, or whose
        series trails its ticks, is ONE incident (one WARN line, the alert producer reads the same verdict from /health);
        its minutes are refilled from Kite's candles, a series behind its ticks at once and a silent one when it ticks
        again. Never restarts anything and never raises into the loop."""
        from .bars import minute_floor
        counts = self.index_feed_counts
        if counts["day"] != now.date():
            counts.update(day=now.date(), incidents=0, refills=0, refilled=0, failed=0)
            self._index_incidents.clear()
        try:
            rows = index_feed.view(self._index_rows(), now)["indices"]
        except Exception as exc:                                   # a bug here never stops the session loop
            emit("index_feed_check_failed", error=type(exc).__name__)
            return
        last_closed = minute_floor(now) - timedelta(minutes=1)
        for row in rows:
            spot, state = row["symbol"], row["state"]
            inc = self._index_incidents.get(spot)
            if state in (index_feed.SILENT, index_feed.BEHIND):
                if inc is None:
                    inc = self._index_incidents[spot] = {"state": state, "since": row["since"], "since_at": row["since_at"],
                                                         "next_try": now, "tries": 0}
                    counts["incidents"] += 1
                    log.warning("index_feed_incident", extra={"log_event": "index_feed_incident", "log_fields": {
                        "symbol": spot, "label": row["label"], "state": state, "since": row["since"], "text": row["text"]}})
                inc["state"] = state
                if state == index_feed.BEHIND and inc["tries"] < len(REFILL_RETRY_S) + 2 and now >= inc["next_try"]:
                    inc["tries"] += 1
                    inc["next_try"] = now + timedelta(seconds=REFILL_RETRY_S[min(inc["tries"], len(REFILL_RETRY_S)) - 1])
                    self._spawn_index_refill(spot, datetime.fromisoformat(inc["since_at"]), last_closed)
            elif state == index_feed.OK and inc is not None:
                del self._index_incidents[spot]
                if inc["tries"] == 0:       # it ticks again before the series fell behind: nothing was refilled yet
                    self._spawn_index_refill(spot, datetime.fromisoformat(inc["since_at"]), last_closed)

    def _spawn_index_refill(self, spot: str, start: datetime, end: datetime) -> None:
        """The minutes of [start, end] are marked missing (readers use Kite history for them) until the refill, from
        Kite's settled candles, has made them whole."""
        from . import bars_read
        from .bars import minute_floor
        rt = self.runtimes.get(spot) or self.contract_symbols.get(spot)
        if rt is not None:
            bars_read.mark_hole(rt, minute_floor(start), end + timedelta(minutes=1))
        if self.auto_backfill:
            self._spawn_refill(self._refill_index(spot, start, end))

    async def _refill_index(self, spot: str, start: datetime, end: datetime) -> None:
        """Refill [start, end] (minutes, IST) of one index spot from Kite's settled candles: the engine's three indices
        through the gap refill (T-4075), a stream-only one by reading its minutes through market-data and putting the ones
        its series lacks (a stream minute is never replaced). A failure keeps the minutes marked missing (readers use Kite
        history for them) and is one WARN line; nothing is retried here beyond the watcher's own schedule."""
        from . import bars_read
        from .bars import in_session, minute_floor, to_ist
        counts = self.index_feed_counts
        counts["refills"] += 1
        start, end = minute_floor(to_ist(start)), minute_floor(to_ist(end))
        settled = minute_floor(self.now().astimezone(IST) - timedelta(minutes=1, seconds=HISTORY_COMPLETE_GRACE_SECONDS))
        end = min(end, settled)
        if start > end:
            return
        label = index_feed.LABEL_OF_SPOT.get(spot, spot)
        try:
            if spot in self.runtimes:
                await self._backfill([spot], start.date(), gap_start=start, gap_end=end)
                added = None
            else:
                rt = self.contract_symbols.get(spot)
                if rt is None:
                    return
                bars = await self._fetch_contract(rt.token, spot, start, end, getattr(rt, "segment", "INDEX"))
                added = 0
                held = rt.stack.series("1m")
                typical = statistics.median([b.n_ticks for b in held]) if held else 0
                partial = {to_ist(b.ts_open) for b in held if b.n_ticks < typical / 2}   # cut by the silence's edges
                for b in bars:
                    ts = to_ist(b.ts_open)
                    if start <= ts <= end and in_session(ts, rt.segment) and (not rt.stack.has(ts) or ts in partial):
                        rt.stack.put(Bar(spot, "1m", ts, b.o, b.h, b.l, b.c, b.v, "HIST_BACKFILL", 0))
                        added += 1
                bars_read.heal_holes(rt, start, end + timedelta(minutes=1))
            counts["refilled"] += 1
            emit("index_feed_refilled", label=label, bars=added if added is not None else "the missing",
                 start=start.strftime("%H:%M"), end=end.strftime("%H:%M"))
        except Exception as exc:
            counts["failed"] += 1
            rt = self.runtimes.get(spot) or self.contract_symbols.get(spot)
            if rt is not None:
                bars_read.mark_hole(rt, start, end + timedelta(minutes=1))
            log.warning("index_feed_refill_failed", extra={"log_event": "index_feed_refill_failed", "log_fields": {
                "label": label, "error": type(exc).__name__, "start": start.strftime("%H:%M"), "end": end.strftime("%H:%M")}})

    def gap_refills_view(self, now: datetime) -> dict:
        """T-4075 (3): today's breaks of the live feed and what was refilled from Kite's settled candles, for the Data
        collection card: each break (from, to, seconds, cause, symbols, stream minutes), the one-minute refill passes
        (asked, refilled, failed, over the day cap, waiting), the longer ranges' refills and how many symbols still
        hold an unrefilled hole. Counts only; read-only."""
        from .bars import to_ist
        today = now.astimezone(IST).date()
        breaks = [{"from": to_ist(g.start).strftime("%H:%M:%S"), "to": to_ist(g.end).strftime("%H:%M:%S"),
                   "seconds": round(g.seconds, 1), "cause": g.cause, "symbols": len(g.symbols),
                   "minutes": len(g.minutes)}
                  for g in list(getattr(self.collector, "gaps", None) or []) if to_ist(g.end).date() == today]
        minute = dict(self.minute_refill_counts)
        if minute["day"] != today:
            minute.update(passes=0, capped=0, refilled=0, failed=0)
        minute.update(day=today.isoformat(), waiting=len(self._minute_refills), running=self._minute_refill_running,
                      day_cap=MINUTE_REFILL_DAY_CAP)
        return {"day": today.isoformat(), "breaks": breaks[-BREAKS_SHOWN:], "breaks_today": len(breaks),
                "minute_refills": minute,
                "range_refills": {**self.refill_counts, "waiting": len(self._refill_due),
                                  "running": len(self.refill_tasks)},
                "symbols_with_a_hole": sum(1 for rt in list(self.runtimes.values()) if getattr(rt, "bar_holes", None))}

    def health(self) -> dict:
        now = self.now()
        skew = round(statistics.median(self.skews), 3) if len(self.skews) >= 20 else None
        from .bars import current_schedule, grid_note
        stats = self.collector.stats() if self.collector else None
        in_session = session_open(now, self.calendar)
        out = build_health(
            cfg=self.cfg, packages=self.packages, universe_error=self.universe_error, config_error=None,
            session_open=in_session, collector=stats,
            signals=count_signals(self.signals_today()), cpu_guard=gpu_evidence(self.cfg.cpu.threads),
            warmup=dict(self.warmup), disk={**self.disk, "spool_mb": self._spool_mb(),
                                            "spool_refused_ticks": getattr(self.spool, "refused_disk", 0) or 0,
                                            "spool_refusing": bool(getattr(self.spool, "refusing", lambda: False)()),
                                            # T-3864: how long the disk took for the spool's fsyncs (a slow disk is seen)
                                            "spool_fsync": getattr(self.spool, "sync_view", lambda: None)()},
            clock_skew_s=skew,
            indicator_backend=self.indicator_backend, store_error=self.store_error,
            gateway=getattr(self.gateway, "stats", None),
            scanner=self.scanner.stats() if self.scanner is not None else None)
        out["session_schedule"] = {**current_schedule().health(now), "data_check": self.schedule_check,  # T-360
                                   "bucket_grid": grid_note(now.astimezone(IST).date())}             # audit F5
        out["signal_readiness"] = self.signal_readiness()                                          # T-410
        out["subscriptions"] = stats.get("subscriptions") if stats else None                       # DF-4 / T-808
        out["bar_leases"] = self.lease_summary()                                                   # T-1552
        # architecture review 26 Oct #1: research off is a degraded flag, never a reason to stop capture or signals
        out["research"] = {"enabled": self.research is not None, "error": self.research_error}
        # review 26 Oct #2: consumer bugs are counted here; they never reach the WebSocket
        out["consumer_errors"] = {"ticks": self.collector.consumer_errors if self.collector else 0,
                                  "tick_loop": self.tick_loop_errors, "delivery": self.delivery_failures}
        out["loop_lag"] = self.loop_lag.summary()                                                # T-2992
        out["gap_refills"] = self.gap_refills_view(now)                                          # T-4075 (3)
        out["index_feed"] = self.index_feed_view(now)                                            # T-4232
        out["late_ticks"] = late_ticks_view(self._builders())                                    # T-3375
        # T-4046: capture is expected while any segment of the stream trades (futures and options to their own close);
        # ``session_open`` above stays the stocks' session (their bars, signals and the scanner)
        import shared.session
        from .collector import STREAM_SEGMENTS
        out["capture"] = capture_state(self.cfg, capture_open(now, self.calendar), stats)
        segments = segment_view(stats, segment_phases(now, self.calendar), float(self.cfg.ws.stale_after_s))
        out["readiness"] = readiness(stats, out["capture"], segments)   # Kite auth / ticks flowing, per segment
        out["readiness"]["session_text"] = shared.session.segments_text(
            now, current_schedule().with_calendar(self.calendar), STREAM_SEGMENTS)
        return out

    # -- scanner / per-stock indicators (R-088; display only) -------------------------------------------------------
    def scanner_payload(self) -> dict:
        """GET /scanner. DISABLED / DEGRADED / scanner off -> 200 with stale:true, a reason and empty lists."""
        now = self.now()
        scfg = self.cfg.scanner
        so = session_open(now, self.calendar)
        universe = sum(1 for r in self.runtimes.values() if r.kind != "INDEX")
        mode = self.cfg.gateway.mode
        if self.disabled or self.scanner is None:
            reason = self.universe_error or capabilities.status_reason(self.cfg, self.packages)[1] or "DISABLED"
            return scanner_mod.stale_payload(scfg, reason=f"DISABLED: {reason}", now=now, session_open=so, universe=universe, mode=mode)
        if not scfg.enabled:
            return scanner_mod.stale_payload(scfg, reason="SCANNER_DISABLED", now=now, session_open=so, universe=universe, mode=mode)
        h = self.health()
        if h["status"] != "READY":
            problems = scanner_mod.partial_problems(h.get("reason"))
            if problems is None:
                return scanner_mod.stale_payload(scfg, reason=f"{h['status']}: {h['reason']}", now=now, session_open=so,
                                                 universe=universe, mode=mode)
            stale, warming = problems
            # T-847: only some instruments are not LIVE: fail closed for THOSE, keep every other row (indices keep their
            # levels). T-862: while warming, serve what is loaded (no ticks yet: the payload stays stale, rows levels-only)
            out = scanner_mod.without_symbols(self.scanner.snapshot(now=now, session_open=so, mode=mode), stale,
                                              reason=f"PARTIAL: {h['reason']}")
            if warming:
                out["stale"], out["warming"] = True, True
            return out
        return self.scanner.snapshot(now=now, session_open=so, mode=mode)

    def _current_ctx(self, rt: SymbolRuntime) -> MarketContext | None:
        """The rules' context on the latest CLOSED 5m bar, built WITHOUT touching any state (None until a bar exists)."""
        if getattr(rt, "ind5", None) is None or not rt.bars5:
            return None
        n = self.cfg.rules.pullback.arm_lookback_bars + 1
        snaps = rt.ind5.snapshots(n)
        if not snaps:
            return None
        bar5 = rt.bars5[-1]
        s15, s60 = rt.ind15.snapshots(1), rt.ind60.snapshots(1)
        gap = rt.gap_pending or (self.collector is not None and rt.symbol in self.collector.gap_open_symbols)
        return MarketContext(symbol=rt.symbol, ts_close=bar5.ts_open + timedelta(minutes=5), bar5=bar5,
                             prev5=rt.bars5[-2] if len(rt.bars5) > 1 else None, snaps5=snaps,
                             snap15=s15[-1] if s15 else None, snap60=s60[-1] if s60 else None, pdc=rt.pdc,
                             bars5=tuple(rt.bars5), gap_open=gap, volume_known=self._volume_known(rt, bar5),
                             prefilter=self._prefilter(rt, bar5))

    @staticmethod
    def _display_price(rt: SymbolRuntime, v: dict) -> dict:
        """The scanner's price block; T-791: while the scanner has no price yet (warm-up after a restart, minutes) the
        latest live tick fills ``ltp``, labelled with its source and time. Indicators and rules never use it."""
        price = {k: v.get(k) for k in ("ltp", "pdc", "pdh", "pdl", "change_pct", "gap_pct", "tag", "tags")} if v else {}
        if price.get("ltp") is None and rt.last_tick is not None:
            ltp, at = rt.last_tick
            price.update(ltp=ltp, ltp_source="live tick (indicators warming up)", ltp_at=at.isoformat() if at else None)
        elif price.get("ltp") is not None:
            # T-1319 (live 22 Oct 12:19): NIFTY 50 lost its ticks at 11:21 and the scanner kept 22,750.90 while the
            # response `as_of` said "now", so the Tracker fired false STOP_HIT alerts. The price carries its own tick time.
            # T-2902: the scanner's own tick; the display tick is a different one after an out-of-order tick.
            price["ltp_at"] = v.get("ltp_at")
        return price

    def indicators_view(self, symbol: str) -> dict | None:
        """GET /indicators/{symbol}: CLOSED-bar indicator values, the CE/PE rule conditions with values, VWAP. None = unknown symbol."""
        from .rules import evaluate
        rt = self.runtimes.get(symbol)
        if rt is None:
            return None
        now = self.now()
        rnd = lambda x, d=4: None if x is None else round(float(x), d)
        snap = lambda series: (series.snapshots(1) or (None,))[-1] if series is not None else None
        bar_at = lambda s: s.ts_open.isoformat() if s is not None and getattr(s.ts_open, "tzinfo", None) else None
        s5, s15, s60 = (snap(getattr(rt, n, None)) for n in ("ind5", "ind15", "ind60"))
        v = rt.scan.view(self.cfg.scanner, now.timestamp()) if rt.scan is not None else {}
        tf5 = {"close": rnd(s5.close) if s5 else None, "ema9": rnd(s5.ema9) if s5 else None, "ema21": rnd(s5.ema21) if s5 else None,
               "ema44": rnd(s5.ema44) if s5 else None, "ema200": rnd(s5.ema200) if s5 else None,
               "rsi14": rnd(s5.rsi14) if s5 else None, "atr14": rnd(s5.atr14) if s5 else None,
               "vol_ma20": rnd(s5.vol_ma20_prev, 1) if s5 else None, "vwap": rnd(scanner_mod.vwap_from_bars(rt.today)),
               "bar_at": bar_at(s5)}   # T-2663: the open time of the closed bar these values are of
        ctx = self._current_ctx(rt)
        st = rt.state
        rules_out = {}
        for side in ("CE", "PE"):
            if not self.cfg.rules.enabled:
                label = "DISABLED"
            elif st.state == "ARMED" and st.side != side:
                label = "WATCH"
            else:
                label = st.state
            conds = []
            if self.cfg.rules.enabled and ctx is not None:
                ev = evaluate(side, ctx, st, self.cfg.rules)
                conds = [{"id": c.id, "label": c.label, "ok": c.ok, "value": rnd(c.value)} for c in ev.conditions]
            rules_out[side.lower()] = {"state": label, "conditions": conds}
        pf = ctx.prefilter if ctx is not None and ctx.prefilter is not None else None
        pfv = v.get("prefilter", {}) if v else {}
        return {
            "symbol": symbol, "instrument_token": rt.token, "as_of": now.astimezone(IST).replace(microsecond=0).isoformat(),
            "warm": {"5m": bool(s5 and s5.warm), "15m": bool(s15 and s15.warm), "60m": bool(s60 and s60.warm)},
            "price": self._display_price(rt, v),
            "tf": {"5m": tf5,
                   "15m": {"close": rnd(s15.close) if s15 else None, "ema200": rnd(s15.ema200) if s15 else None,
                           "rsi14": rnd(s15.rsi14) if s15 else None, "atr14": rnd(s15.atr14) if s15 else None, "bar_at": bar_at(s15)},
                   "60m": {"close": rnd(s60.close) if s60 else None, "rsi14": rnd(s60.rsi14) if s60 else None, "bar_at": bar_at(s60)}},
            "rules": rules_out,
            "prefilter": {"enabled": bool(self.cfg.scanner.prefilter.enabled),
                          "ce": (pf or pfv).get("ce"), "pe": (pf or pfv).get("pe")},
            "indicator_backend": self.indicator_backend,
        }

    def _spool_mb(self) -> float | None:
        try:
            return round(self._mods["spool"].spool_size_mb(self.cfg.data_root), 1) if self._mods else None
        except Exception:
            return None

    def state_view(self) -> dict:
        out = {}
        for sym, rt in self.runtimes.items():
            st = rt.state
            snaps = rt.ind5.snapshots(1) if getattr(rt, "ind5", None) else ()
            last = snaps[-1] if snaps else None
            out[sym] = {"state": st.state, "side": st.side, "signals_today": st.signals_today, "reason": st.reason,
                        "warm": rt.warm, "gap_open": rt.gap_pending, "last_close": rt.last_close, "pdc": rt.pdc,
                        "ema44": last.ema44 if last else None, "rsi14": last.rsi14 if last else None,
                        "atr14": last.atr14 if last else None}
        return {"symbols": out, "count": len(out), "strategy_enabled": bool(self.cfg.rules.enabled),
                "config_hash": self.cfg.hash}


# --- FastAPI app ---------------------------------------------------------------------------------------------------
async def _fed(engine, symbol: str) -> None:
    """T-3864 review 2: before a bar read of ``symbol``, the ticks a paused drain has already spooled for it (and for
    its index's future, whose volume completes the index minute) reach the bar path first, at most
    loop_slice.READ_WAIT_S; /ticks/latest never waits. Before T-3864 such a read waited for the whole drain."""
    c = getattr(engine, "collector", None)
    wait = getattr(c, "wait_fed", None)
    if wait is None:
        return
    names = [symbol, *(f for f, s in (getattr(engine, "fut_symbols", None) or {}).items() if s == symbol)]
    await wait(names)


def create_app(engine: "Engine | None", config_error: str | None = None):
    from fastapi import Body, FastAPI, Query
    app = FastAPI(title="Market Minds signal engine", docs_url=None, redoc_url=None, openapi_url=None)
    from shared.observability.service_token import install_service_token_guard
    install_service_token_guard(app, 'collector')  # T-2502: POST /leases subscribes contracts; writes need the token

    @app.get("/health/live")
    async def health_live():
        """T-2123: liveness for the Docker healthcheck: the process and its event loop answer (always 200 while running).
        A capture-down state (the ticker off in session, /health 503) is the watchdog's stream incident and alert
        (T-2126), never a container restart: restarting the collector cannot bring the stream back and loses ticks."""
        return {"status": "live", "service": "live-signals"}

    @app.get("/health")
    async def health():
        """Review 26 Oct #3: 503 while capture is expected and off (in session: no collector, or the ticker down beyond
        the grace), so the Docker healthcheck, the watchdog and the deploy smoke stop counting it healthy."""
        from fastapi.encoders import jsonable_encoder
        from fastapi.responses import JSONResponse
        if engine is None:
            body = disabled_config_health(config_error or "unknown", gpu_evidence())
            body["capture"] = capture_state(None, capture_open(datetime.now(timezone.utc), load_calendar()), None)
            body["readiness"] = readiness(None, body["capture"])
        else:
            body = await asyncio.to_thread(engine.health)
        return JSONResponse(jsonable_encoder(body), status_code=200 if body["capture"]["healthy"] else 503)

    @app.get("/health/ready")
    async def health_ready():
        """Readiness apart from liveness: Kite auth and ticks flowing in session (health.readiness). REPORTING ONLY:
        always 200 with the state in the body; no healthcheck, watchdog restart or deploy reads it as a gate."""
        if engine is None:
            cap = capture_state(None, capture_open(datetime.now(timezone.utc), load_calendar()), None)
            return readiness(None, cap)
        body = await asyncio.to_thread(engine.health)
        return body["readiness"]

    @app.get("/capture/minutes")
    async def capture_minutes(date: str = Query(..., pattern=r"^\d{4}-\d{2}-\d{2}$")):
        """T-2457 part 2: per IST minute of ``date``, the ticks the spool took and the 1-minute bars the engine closed
        (the day's spool folder, minutes.json; today's counts flushed first). Read-only; empty when nothing was kept."""
        from datetime import date as _date
        from . import spool as spool_mod
        if engine is not None and engine.minute_counts is not None:
            await asyncio.to_thread(engine.minute_counts.flush)
        root = engine.cfg.data_root if engine is not None else None
        minutes = await asyncio.to_thread(spool_mod.read_minutes, root, _date.fromisoformat(date)) if root else {}
        return {"day": date, "minutes": minutes, "kept": bool(minutes),
                "source": "the collector's day spool (minutes.json: ticks by receive minute, bars by bar minute)"}

    @app.get("/capture/coverage")
    async def capture_coverage(day: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")):
        """T-3515, read-only: one session's coverage facts (intended, planned, subscribed, seen and last seen per
        exchange / underlying / expiry / strike band; the contracts subscribed and seen). Today's are counted now from
        the running capture; another day's come from its stored record (capture/coverage-<day>.json, the collector's
        own single-writer file). Never a claim of complete capture."""
        import shared.session
        from fastapi.responses import JSONResponse
        from shared.contracts.capture_coverage import read_coverage
        raw =getattr(engine, "raw_capture", None) if engine is not None else None
        if raw is None:
            return JSONResponse(status_code=503, content={"error": "CAPTURE_UNAVAILABLE"})
        now = raw._clock()
        today = datetime.fromtimestamp(now, shared.session.IST).date().isoformat()
        if day in (None, today) and raw.plan_day == today:
            return {**await asyncio.to_thread(raw.coverage, now, True), "stored": False}
        body = await asyncio.to_thread(read_coverage, raw.root, day or today)
        if body is None:
            return JSONResponse(status_code=404, content={"error": "NO_COVERAGE_RECORD", "day": day or today})
        return {**body, "stored": True}

    @app.get("/capture/evaluating")
    async def capture_evaluating_get():
        from .capture_pool import read_evaluating
        raw = getattr(engine, "raw_capture", None) if engine is not None else None
        rows = await asyncio.to_thread(read_evaluating, raw.root) if raw is not None else []
        return {"contracts": rows, "count": len(rows),
                "applies": "at the next morning plan (the day's set never moves in the session)"}

    @app.post("/capture/evaluating")
    async def capture_evaluating_post(body: dict = Body(...)):
        """T-3531 class 2, the strategy engine's hook (ideas service, service token): ``{"contracts": ["NFO:SYM", ...]}``
        replaces the list of contracts under evaluation (at most capture.evaluating_max; NFO / BFO ids only). It ranks
        right after the open positions' legs at the next morning plan. Market identities only, never account data."""
        from fastapi.responses import JSONResponse
        from .capture_pool import write_evaluating
        raw = getattr(engine, "raw_capture", None) if engine is not None else None
        rows = body.get("contracts") if isinstance(body, dict) else None
        cap = int(engine.cfg.capture.evaluating_max) if engine is not None else 0
        if not isinstance(rows, list) or len(rows) > cap or not all(
                isinstance(x, str) and re.fullmatch(r"(NFO|BFO):[A-Z0-9&\-]{1,40}", x) for x in rows):
            return JSONResponse(status_code=422, content={"error": "INVALID_EVALUATING", "max": cap})
        if raw is None:
            return JSONResponse(status_code=503, content={"error": "CAPTURE_UNAVAILABLE"})
        ids = list(dict.fromkeys(rows))
        await asyncio.to_thread(write_evaluating, raw.root, ids, raw._clock())
        return {"accepted": len(ids), "applies": "at the next morning plan"}

    @app.get("/state")
    async def state():
        return engine.state_view() if engine is not None else {"symbols": {}, "count": 0, "config_hash": None}

    @app.get("/signals")
    async def signals(date: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")):
        if engine is None or engine.state_store is None:
            return {"session": date, "signals": []}
        day = date or engine._today().isoformat()
        rows = await asyncio.to_thread(engine.state_store.signals, day)
        return {"session": day, "mode": engine.cfg.gateway.mode, "strategy_enabled": bool(engine.cfg.rules.enabled),
                "family_status": "UNPROVEN", "calibrated": False, "signals": rows,
                "record": "delivery log; what ideas received and decided is ideas engine_signals (T-2837)"}

    @app.get("/research")
    async def research(date: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")):
        """strategy_lab research ledger: every CANDIDATE and REJECTED decision of the day (observe-only, never orders)."""
        lab = getattr(engine, "research", None) if engine is not None else None
        if lab is None:
            return {"session": date, "enabled": False, "decisions": []}
        day = date or engine._today().isoformat()
        rows = await asyncio.to_thread(lab.ledger.rows, day)
        return {"session": day, "enabled": True, "label": "RESEARCH · SHADOW · observe-only · not approvable",
                **lab.status(), "decisions": rows}

    @app.get("/scanner")
    async def scanner():
        if engine is None:
            return scanner_mod.stale_payload(None, reason=f"DISABLED: CONFIG_INVALID: {config_error or 'unknown'}"[:300],
                                             now=datetime.now(timezone.utc))
        return await asyncio.to_thread(engine.scanner_payload)

    @app.get("/indicators/{symbol}")
    async def indicators(symbol: str):
        from fastapi.responses import JSONResponse
        sym = symbol.strip().upper()
        if not _SYMBOL_RE.fullmatch(sym):
            return JSONResponse(status_code=422, content={"error": "INVALID_SYMBOL", "detail": "symbol must be 1-40 of [A-Z0-9&-] with single inner spaces"})
        # on the event-loop thread on purpose: it reads the live bar deques/lists the loop mutates (O(375) + two rule evaluations)
        if engine is not None:
            await _fed(engine, sym)
        view = engine.indicators_view(sym) if engine is not None else None
        if view is None:
            return JSONResponse(status_code=404, content={"error": "UNKNOWN_SYMBOL", "symbol": sym})
        return view

    @app.get("/bars/{token}")
    async def bars_1m(token: int, since: str | None = Query(default=None, max_length=64),
                      leased: bool = Query(default=False)):
        """T-1176: CLOSED 1m bars of one instrument for the Orchestrator (contract: ideas/bar_source.py).
        Read-only, no Kite call; on the event-loop thread on purpose (it reads the live bar deques the loop mutates).
        T-1552: ``leased=true`` also answers for a leased option contract (decisions ask only behind
        ideas.option_bars_source = stream); without it a contract is UNKNOWN_TOKEN, as before stage 3."""
        from fastapi.responses import JSONResponse
        from . import bars_read
        if engine is None or engine.disabled:
            return JSONResponse(status_code=503, content={"error": "ENGINE_UNAVAILABLE"})
        when = bars_read.parse_since(since) if since is not None else None
        if since is not None and when is None:
            return JSONResponse(status_code=422, content={"error": "INVALID_SINCE", "detail": "ISO-8601 with an offset"})
        rt = bars_read.find_runtime(engine, token, leased=leased)
        if rt is None:
            return JSONResponse(status_code=404, content={"error": "UNKNOWN_TOKEN", "token": token})
        await _fed(engine, rt.symbol)
        return bars_read.bars_view(engine, rt, when, engine.now())

    # -- price watch (8 Oct 2026, "position prices lag"): the Tracker's open-position contracts on the engine's ONE
    # Kite WebSocket. A read leases the tokens (collector.WATCH_LEASE_S); ticks never enter spool, bars or signals.
    # T-2528: the lease subscribes up to 200 tokens, so both routes are POSTs and need the service token like
    # POST /leases (the ai container shares the private network and has no token); prices only, no Kite REST call.
    def _tokens(raw: str | None):
        parts = [p.strip() for p in (raw or "").split(",") if p.strip()]
        if len(parts) > 200 or not all(p.isdigit() and len(p) <= 12 for p in parts):
            return None
        return sorted({int(p) for p in parts})

    def _unavailable(reason: str) -> dict:
        return {"ws": {"state": "unavailable", "connected": False, "reason": reason}, "ticks": {}}

    # -- T-1552 / T-1553 stage 3: bar leases. Private network, and the POST needs the machine's service token (T-2502:
    # the ai container is on the same network and has no token); market data only, no account data.
    @app.post("/leases")
    async def leases_post(body: dict = Body(...)):
        """``{"contracts": [{"token": int, "symbol": "NIFTY26OCT24500CE"}, ...], "tier": "D"|"C"|"P", "ttl_s": 300}``:
        lease (or renew) option contracts into the stream: subscribed, tick tape recorded, 1m bars built. Tiers
        (T-2526): D open positions, C ideas and Desk cards, P the fast pass's picks; a full cap evicts a lower tier."""
        from fastapi.responses import JSONResponse
        rows = body.get("contracts") if isinstance(body, dict) else None
        tier = str((body or {}).get("tier") or "C").upper() if isinstance(body, dict) else "C"
        ttl = (body or {}).get("ttl_s") if isinstance(body, dict) else None
        if not isinstance(rows, list) or len(rows) > 200 or tier not in ("D", "C", "P") or (
                ttl is not None and (isinstance(ttl, bool) or not isinstance(ttl, (int, float)) or not 1 <= ttl <= 3600)):
            return JSONResponse(status_code=422, content={"error": "INVALID_LEASE"})
        contracts = {}
        for row in rows:
            token = row.get("token") if isinstance(row, dict) else None
            symbol = row.get("symbol") if isinstance(row, dict) else None
            if isinstance(token, bool) or not isinstance(token, int) or not 0 < token < 10 ** 12 \
                    or not isinstance(symbol, str) or not symbol:
                return JSONResponse(status_code=422, content={"error": "INVALID_LEASE"})
            contracts[token] = symbol
        if engine is None or engine.disabled or getattr(engine, "collector", None) is None:
            return JSONResponse(status_code=503, content={"error": "ENGINE_UNAVAILABLE"})
        return engine.lease_contracts(contracts, float(ttl) if ttl is not None else None, tier)

    @app.get("/leases")
    async def leases_get():
        if engine is None or engine.disabled or getattr(engine, "collector", None) is None:
            return {"leases": [], "contracts": [], "state": "unavailable"}
        return engine.leases_view()

    # -- T-1552 item 5: Kite WebSocket order updates of the logged-in user, passed through READ-ONLY for the trade
    # tracker (docs/architecture/market-data-owner.md "Order updates"). Allowed fields only, memory only, never logged.
    @app.get("/orders/updates")
    async def order_updates(after: int = Query(default=0, ge=0), limit: int = Query(default=200, ge=1, le=500)):
        c = getattr(engine, "collector", None) if engine is not None else None
        if c is None:
            return {"seq": 0, "first_seq": 1, "missed": False, "updates": [],
                    "ws": _unavailable("collector not started")["ws"], "source": "KITE_WEBSOCKET_ORDER_UPDATE"}
        return c.order_updates(after, limit)

    @app.get("/orders/stream")
    async def order_stream(after: int = Query(default=0, ge=0), heartbeat_s: float = Query(default=15.0, ge=0.5, le=60),
                           once: bool = Query(default=False)):
        """Server-sent events: one ``data:`` line per batch of new order updates (``seq`` > ``after``) and a heartbeat
        with the socket state; ``once=true`` sends one event and ends (diagnostics, tests)."""
        from fastapi.responses import StreamingResponse

        async def events():
            seq = after
            while True:
                c = getattr(engine, "collector", None) if engine is not None else None
                if c is None:
                    yield f"data: {json.dumps({'seq': seq, 'updates': [], 'ws': _unavailable('collector not started')['ws']})}\n\n"
                    if once:
                        return
                    await asyncio.sleep(heartbeat_s)
                    continue
                await c.wait_orders(seq, heartbeat_s)
                view = c.order_updates(seq, 500)
                seq = max([seq] + [r["seq"] for r in view["updates"]])
                yield f"data: {json.dumps(view)}\n\n"
                if once:
                    return

        return StreamingResponse(events(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})

    @app.post("/ticks/latest")
    async def ticks_latest(tokens: str = Query(default=""), tier: str = Query(default="D", pattern="^[CDVcdv]$")):
        from fastapi.responses import JSONResponse
        wanted = _tokens(tokens)
        if wanted is None:
            return JSONResponse(status_code=422, content={"error": "INVALID_TOKENS"})
        c = getattr(engine, "collector", None) if engine is not None else None
        if c is None:
            return _unavailable("engine disabled" if engine is None or engine.disabled else "collector not started")
        refused = c.want(wanted, tier=tier)
        # T-3864: answered as ready JSON. Every value is a plain number, string, list or None (Collector._note_watch),
        # so FastAPI's own conversion of the body (a Python walk over every field of up to 200 quotes) only cost time
        # on the loop that also feeds the ticks: measured 3.5 ms a read against 0.4 ms (200 tokens, 79 KB), and
        # market-data's readers come in bursts at the minute close with 0.3 s to spare. The bytes are the same.
        return JSONResponse({**c.watch_view(wanted), "refused": refused,
                             "as_of": datetime.now(timezone.utc).isoformat()})

    @app.post("/ticks/stream")
    async def ticks_stream(tokens: str = Query(default=""), heartbeat_s: float = Query(default=5.0, ge=0.5, le=30),
                           tier: str = Query(default="D", pattern="^[CDVcdv]$"),
                           once: bool = Query(default=False)):
        """Server-sent events: one `data:` line per batch of watched ticks (and a heartbeat with the socket state).
        ``once=true`` sends the first event and ends (diagnostics, tests)."""
        from fastapi.responses import JSONResponse, StreamingResponse
        wanted = _tokens(tokens)
        if wanted is None:
            return JSONResponse(status_code=422, content={"error": "INVALID_TOKENS"})

        async def events():
            seq, sent = -1, {}
            last_beat = 0.0
            while True:
                c = getattr(engine, "collector", None) if engine is not None else None
                if c is None:
                    yield f"data: {json.dumps(_unavailable('collector not started'))}\n\n"
                    if once:
                        return
                    await asyncio.sleep(heartbeat_s)
                    continue
                refused = c.want(wanted, tier=tier)
                seq = await c.wait_watch(seq, timeout=min(heartbeat_s, collector_lease_renew_s))
                view = c.watch_view(wanted)
                fresh = {k: v for k, v in view["ticks"].items() if sent.get(k) != v["recv_epoch"]}
                beat = time.monotonic() - last_beat >= heartbeat_s
                if fresh or beat:
                    sent.update({k: v["recv_epoch"] for k, v in fresh.items()})
                    last_beat = time.monotonic()
                    yield f"data: {json.dumps({'ws': view['ws'], 'ticks': fresh, 'refused': refused, 'subscribed': view.get('subscribed'), 'as_of': datetime.now(timezone.utc).isoformat()})}\n\n"
                    if once:
                        return

        return StreamingResponse(events(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})

    return app


collector_lease_renew_s = 10.0     # a stream renews its lease at least this often (lease is 30 s)


async def serve(cfg: "Config | None", config_error: str | None = None) -> None:
    import uvicorn
    engine = Engine(cfg) if cfg is not None else None
    if engine is not None:
        await engine.start()
        engine.run_background()
    # Compose services communicate through a private bridge network. Keep the
    # loopback-only default on Windows/WSL hosts; Docker does not publish 8005.
    host = ("0.0.0.0" if os.getenv("MARKETMIND_DOCKER_NETWORK", "").strip() == "1"
            else cfg.service.host if cfg else "127.0.0.1")
    port = cfg.service.port if cfg else 8005
    app = create_app(engine, config_error)
    server = uvicorn.Server(uvicorn.Config(app, host=host, port=port, log_level="warning",
                                           access_log=False, timeout_graceful_shutdown=3))
    loop = asyncio.get_running_loop()
    for sig in (os_signal.SIGTERM, os_signal.SIGINT):
        try:
            loop.add_signal_handler(sig, lambda: setattr(server, "should_exit", True))
        except NotImplementedError:
            pass
    try:
        await server.serve()
    finally:
        if engine is not None:
            await engine.shutdown()


def main() -> None:
    """``python -m collector``: guard FIRST, then config, telemetry and the service."""
    from types import SimpleNamespace
    config_error, cfg = None, None
    try:
        cfg = load_config()
        apply_cpu_guard(cfg)
    except ConfigError as exc:
        config_error = str(exc)
        apply_cpu_guard(SimpleNamespace(cpu=SimpleNamespace(threads=2)))
    try:
        from shared.observability.client import configure
        configure("SIGNAL_ENGINE")
    except Exception:
        logging.basicConfig(level=logging.INFO)
    asyncio.run(serve(cfg, config_error))

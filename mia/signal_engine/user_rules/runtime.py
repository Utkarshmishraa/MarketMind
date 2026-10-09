"""T-643: runs the user's rules beside the live signal engine, SHADOW ONLY.

The engine hands every dispatch of closed candles to :meth:`UserRulesRuntime.on_dispatch` (the one hook in
``service.Engine._dispatch``, a no-op while the feature is off). This module then:
* reads the symbol's new CLOSED 1-minute bars from ``rt.today`` and new CLOSED candles from the engine's
  ``TimeframeStack`` (its bar builder; nothing is re-built here);
* evaluates the rules on each new candle (evaluator.py) and tracks each trigger's outcome on 1-minute bars
  (outcomes.py);
* writes ONLY shadow rows (store.py) on its own single-thread executor, so the event loop never waits on SQLite.

It never touches the engine's state machine, gateway, signals table or alerts, never calls the Orchestrator, and holds
no reference to the gateway: a rule can never create an inbox item, an alert or an order. History for the indicator
warm-up is read once per session in a worker thread (``asyncio.to_thread``). A data gap defers evaluation until the
engine's back-fill has repaired the bars (fail closed, nothing lost; such rows are flagged ``late``). Any error is
counted and logged; it never propagates into the engine.
"""
from __future__ import annotations

import asyncio
import hashlib
import logging
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import Callable, Optional

from .. import bars as bars_mod
from .evaluator import IST, SymbolRules, resolve_at
from .loader import LABEL, RuleSet
from .outcomes import CLOSED, INCOMPLETE, NO_ENTRY, OPEN, WAITING_ENTRY, Trade
from .store import ShadowStore

log = logging.getLogger("signal_engine.user_rules")
ONE_MIN = timedelta(minutes=1)
LATE_AFTER = timedelta(minutes=5)       # a candle evaluated later than this after its close is flagged late (replay)
FINALIZE_AFTER = timedelta(minutes=1)   # open trades are closed this long after the session's time_exit
FINALIZE_EVERY_S = 30.0


def emit(event: str, **fields) -> None:
    log.info(event, extra={"athena_event": event, "athena_fields": fields})


def trigger_id(rule_id: str, symbol: str, bar_open: datetime) -> str:
    raw = f"user_rule|{rule_id}|{symbol}|{bar_open.astimezone(IST).isoformat()}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def _r(x, d=4):
    return None if x is None else round(float(x), d)


@dataclass
class SymState:
    day: date
    rules: SymbolRules
    last_1m: Optional[datetime] = None
    trades: dict = field(default_factory=dict)        # trigger_id -> Trade (today, not yet final)


class UserRulesRuntime:
    def __init__(self, ruleset: RuleSet, store: ShadowStore, *, now: Callable[[], datetime] | None = None,
                 history: Callable | None = None, sync_writes: bool = False, schedule=None):
        self.ruleset = ruleset
        self.store = store
        self.now = now or (lambda: datetime.now(timezone.utc))
        self.history = history                      # (engine, symbol, day) -> list[Bar] of prior sessions' 1m bars
        self.schedule = schedule
        self.rules_by_id = {r.id: r for r in ruleset.rules}
        self.instruments = ruleset.instruments()
        self.sym: dict[str, SymState] = {}
        self.seeding: set = set()
        self.stats = {"dispatches": 0, "deferred_gap": 0, "errors": 0, "writes": 0, "seeded": 0}
        self.last_error: Optional[str] = None
        self._sync = sync_writes
        self._pool = None if sync_writes else ThreadPoolExecutor(max_workers=1, thread_name_prefix="user-rules-db")
        self._tasks: set = set()

    # -- writes (FIFO on one worker thread; synchronous in tests) -------------------------------------------------
    def _write(self, fn, *args) -> None:
        def run():
            try:
                fn(*args)
                self.stats["writes"] += 1
            except Exception as exc:
                self.stats["errors"] += 1
                self.last_error = f"store: {type(exc).__name__}"
                emit("user_rules_store_failed", error=type(exc).__name__)
        if self._pool is None:
            run()
        else:
            self._pool.submit(run)

    def flush(self) -> None:
        """Wait until every queued write is done (tests, shutdown)."""
        if self._pool is not None:
            self._pool.submit(lambda: None).result(timeout=10)

    def close(self) -> None:
        if self._pool is not None:
            self._pool.shutdown(wait=True)
        self.store.close()

    # -- the engine hook ----------------------------------------------------------------------------------------
    def on_dispatch(self, engine, rt, closed) -> None:
        """Called by Engine._dispatch on the event loop. Never raises."""
        if rt.symbol not in self.instruments:
            return
        try:
            self.stats["dispatches"] += 1
            self._on_dispatch(engine, rt)
        except Exception as exc:
            self.stats["errors"] += 1
            self.last_error = f"{type(exc).__name__}: {str(exc)[:120]}"
            emit("user_rules_error", symbol=rt.symbol, error=type(exc).__name__)

    def _on_dispatch(self, engine, rt) -> None:
        if not getattr(rt, "warm", False) or getattr(rt, "stack", None) is None or not rt.today:
            return
        day = rt.today[-1].ts_open.astimezone(IST).date()
        ss = self.sym.get(rt.symbol)
        if ss is None or ss.day != day:
            if rt.symbol not in self.seeding:
                self.seeding.add(rt.symbol)
                try:
                    task = asyncio.get_running_loop().create_task(self.seed(engine, rt, day))
                    self._tasks.add(task)
                    task.add_done_callback(self._tasks.discard)
                except RuntimeError:                      # no running loop (direct calls in tests)
                    self.seeding.discard(rt.symbol)
            return
        if rt.gap_pending or (getattr(engine, "collector", None) is not None
                              and rt.symbol in getattr(engine.collector, "gap_open_symbols", ())):
            self.stats["deferred_gap"] += 1
            return
        self.advance(ss, rt)

    # -- warm-up ------------------------------------------------------------------------------------------------
    async def seed(self, engine, rt, day: date) -> None:
        """Seed the indicator series from prior sessions (worker thread), then replay today's closed bars
        deterministically (idempotent rows: a restart re-creates nothing)."""
        try:
            hist = await asyncio.to_thread(self._load_history, engine, rt.symbol, day)
            sr = SymbolRules(rt.symbol, self.ruleset.rules, self.schedule)
            by_tf = {tf: bars_mod.aggregate(hist, tf, include_partial=False) for tf in sr.tfs}
            await asyncio.to_thread(sr.seed, by_tf)
            self._write(self.store.mark_incomplete_before, day.isoformat())
            ss = SymState(day, sr)
            self.sym[rt.symbol] = ss
            self.stats["seeded"] += 1
            emit("user_rules_seeded", symbol=rt.symbol, day=day.isoformat(),
                 candles={tf: len(v) for tf, v in by_tf.items()})
            if not rt.gap_pending:
                self.advance(ss, rt)
        except Exception as exc:
            self.stats["errors"] += 1
            self.last_error = f"seed: {type(exc).__name__}"
            emit("user_rules_seed_failed", symbol=rt.symbol, error=type(exc).__name__)
        finally:
            self.seeding.discard(rt.symbol)

    def _load_history(self, engine, symbol: str, day: date) -> list:
        if self.history is not None:
            return list(self.history(engine, symbol, day))
        warm = engine._mods["warmup"]
        root = engine.parquet.root if getattr(engine, "parquet", None) is not None else None
        return warm.load_minute_history(engine._history_path(symbol), day, engine._sessions_needed(), root)

    # -- incremental processing -----------------------------------------------------------------------------------
    def advance(self, ss: SymState, rt) -> None:
        """Process, in time order, every new closed 1m bar and every new closed candle of the rules' timeframes."""
        new_1m = []
        for b in reversed(rt.today):
            if ss.last_1m is not None and b.ts_open <= ss.last_1m:
                break
            new_1m.append(b)
        new_1m.reverse()
        events = [(b.ts_open + ONE_MIN, 0, b) for b in new_1m]
        for tf in ss.rules.tfs:
            last = ss.rules.last_ts.get(tf)
            for b in rt.stack.series(tf):
                if last is None or b.ts_open > last:
                    events.append((bars_mod.bucket_end(b.ts_open, tf), 1, b))
        if not events:
            return
        events.sort(key=lambda e: (e[0], e[1]))
        now = self.now()
        for at, kind, b in events:
            if kind == 0:
                ss.last_1m = b.ts_open
                self._step_trades(ss, b)
                continue
            is_today = b.ts_open.astimezone(IST).date() == ss.day
            upto = [x for x in rt.today if x.ts_open + ONE_MIN <= at] if is_today else ()
            for ev in ss.rules.on_bar(b, upto, evaluate=is_today):
                if ev.fired:
                    self._record(ss, rt.symbol, b, ev, late=now - at > LATE_AFTER)

    def _step_trades(self, ss: SymState, bar) -> None:
        for tid, tr in list(ss.trades.items()):
            if tr.step(bar):
                self._write(self.store.update_outcome, tid, tr.status, tr.outcome())
            if tr.status in (CLOSED, NO_ENTRY, INCOMPLETE):
                del ss.trades[tid]

    def _record(self, ss: SymState, symbol: str, bar, ev, late: bool) -> None:
        rule = self.rules_by_id[ev.rule_id]
        sched = ss.rules.schedule
        end = resolve_at(rule.exits.time_exit, ss.day, sched)
        atr = ev.values.get(rule.exits.atr)
        tid = trigger_id(rule.id, symbol, bar.ts_open)
        values = {k: (_r(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else v)
                  for k, v in ev.values.items()}
        tr = None
        if end is not None and atr is not None and atr > 0:
            tr = Trade(tid, ev.bar_close, end, float(atr), rule.exits.stop_atr, rule.exits.targets_atr)
            status, outcome = WAITING_ENTRY, tr.outcome()
        else:
            status, outcome = INCOMPLETE, {"status": INCOMPLETE, "reason": "no ATR or no session end for the exits"}
        row = {"trigger_id": tid, "session": ss.day.isoformat(), "rule_id": rule.id, "rule_name": rule.name,
               "rule_hash": rule.rule_hash, "symbol": symbol, "timeframe": bar.tf,
               "bar_open": bar.ts_open.astimezone(IST).isoformat(), "bar_close": ev.bar_close.astimezone(IST).isoformat(),
               "o": bar.o, "h": bar.h, "l": bar.l, "c": bar.c, "values": values, "conditions": ev.conditions,
               "entry_reference": "next_open", "status": status, "outcome": outcome, "label": LABEL,
               "data_label": "LIVE", "late": late, "evaluated_at": self.now().astimezone(IST).isoformat()}
        self._write(self.store.insert, row)
        if tr is not None:
            ss.trades[tid] = tr
        emit("user_rule_shadow_trigger", rule=rule.id, symbol=symbol, bar_close=row["bar_close"], close=bar.c,
             late=late, mode="SHADOW")

    # -- session end ----------------------------------------------------------------------------------------------
    def finalize_due(self) -> int:
        """Close open trades whose session time-exit has passed: the last 1-minute bar of a session may never be
        dispatched (no tick after the close), so the trade exits at the close of the last bar seen."""
        now = self.now()
        n = 0
        for ss in self.sym.values():
            for tid, tr in list(ss.trades.items()):
                if now >= tr.session_end + FINALIZE_AFTER:
                    changed = tr._time_exit(None) if tr.status == OPEN else tr.abandon()
                    if changed:
                        self._write(self.store.update_outcome, tid, tr.status, tr.outcome())
                        n += 1
                    del ss.trades[tid]
        return n

    async def finalize_loop(self) -> None:
        while True:
            try:
                self.finalize_due()
            except Exception as exc:
                self.stats["errors"] += 1
                emit("user_rules_finalize_failed", error=type(exc).__name__)
            await asyncio.sleep(FINALIZE_EVERY_S)

    # -- read side ------------------------------------------------------------------------------------------------
    def diagnostics(self) -> dict:
        per_rule = {}
        for ss in self.sym.values():
            for rid, ev in ss.rules.last_eval.items():
                per_rule[rid] = {"bar_close": ev.bar_close.astimezone(IST).isoformat(), "fired": ev.fired,
                                 "all_true": ev.all_true, "reason": ev.reason, "conditions": ev.conditions}
        return {"stats": dict(self.stats), "evaluation": {s: dict(v.rules.stats) for s, v in self.sym.items()},
                "last_evaluation": per_rule, "open_trades": sum(len(v.trades) for v in self.sym.values()),
                "last_error": self.last_error}

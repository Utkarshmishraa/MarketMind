"""MVP-004 / 005 / 008 (owner 11 Nov 2026): the raw capture plane next to the engine's own connection.

``RawCapture`` is what the Collector calls: ``record`` stores every packet of the engine's connection raw (connection
0) before the engine validates it; ``step`` runs the extra capture connections and writes their packets; ``stats`` is
the ``/health`` raw_capture block (collector.raw_capture.CaptureHealth) with the coverage record.

Extra connections (``capture.extra_connections``, 0-2; the engine's connection is the first of Kite's three per API
key, https://kite.trade/docs/connect/v3/websocket/, retrieved 11 Nov 2026) carry the planned F&O contracts
(collector.instruments.plan), at most ``capture.per_connection`` each (<= 3000), full mode. Their packets go ONLY to the
raw spool: never the engine's bars, rules or scanner. They run only while the engine's own connection is up or
reconnecting (a valid Kite session, a due stream): an invalid session or a quiet market stops them, so they never
hammer Kite. Each has its own jittered, capped reconnect back-off (collector.reconnect_delay). Packets wait in a bounded
queue (``capture.max_pending``) for the event loop; an overflow is counted and shown as a data failure, never silent.
Ports come from a factory (the Kite port is collector.KiteTickerAdapter, the one Kite WebSocket owner).
T-3408 (owner 12 Nov 2026, two Kite keys): ``capture.other_key_connections`` (0-3) more connections run on the OTHER
logged-in key (``other_port_factory``, collector.StreamKeys.other), with the next contracts of the same plan, so no
contract is on two keys and neither key holds more than Kite's 3 connections. They open only while that other key is
logged in (``other_ready``); otherwise they stay idle and the coverage record shows their contracts as not subscribed.
When the engine's connection moves to another key, every extra connection restarts so each lands on its key again.
"""
from __future__ import annotations

import json
import logging
import os
import random
import threading
import time
from collections import deque
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Callable, Dict, List, Mapping, Optional, Sequence, Set

from shared.contracts.capture_coverage import coverage_path
from shared.contracts.kite_names import is_index

import shared.session

from .bars import IST, current_schedule
from .instruments import KITE_INSTRUMENTS_PER_CONNECTION, UNJUDGED, Instrument, coverage
from .raw_capture import CaptureHealth, RawSpool
from .raw_retention import KeepLedger, disk_budget
from .telemetry import emitter

log = logging.getLogger("collector.capture_pool")
_emit = emitter(log)
DRAIN_PER_STEP = 50_000                 # pool packets written per loop step (the rest wait: storage lag)
CONNECT_TIMEOUT_S = 45.0                # a port neither open nor failed by then is restarted (as the engine's)
HOUSEKEEP_EVERY_S = 60.0                # T-3302: the keep ledger is written and the disk budget re-read this often
KEY_WORDS ={"engine": "the engine's key", "other": "the second key"}
KEY_MOVES_KEPT = 10                     # T-3856: the engine's newest key moves kept for the status (a bound, no value)


def other_key_idle(engine_account: Optional[str]) -> str:
    """T-3856 (the detail said "the second Kite key", which names no account): why a capture connection of the other
    key is idle, naming the account by its registered label (shared.contracts.kite_session, config/kite_limits.yaml
    ``accounts``): every registered account the engine's connection does not run on. Labels only, never a key."""
    from shared.contracts.kite_session import account_ids, account_meta
    others = [account_meta(a)["label"] for a in account_ids() if a != engine_account]
    if not others:
        return "no other Kite account is registered: this connection's contracts are not captured"
    return f"{' and '.join(others)} not logged in to Kite: this connection's contracts are not captured"
ACTIVE_MAIN_STATES = ("connected", "connecting", "disconnected", "stale", "noreconnect", "error")


def evaluating_path(root: Path) -> Path:
    """T-3531 class 2: the contracts the strategy engine published as under evaluation (POST /capture/evaluating)."""
    return Path(root) / "capture" / "evaluating.json"


def rotation_path(root: Path) -> Path:
    """T-3579: the rotation ledger, canonical id -> the last session day the contract was rotated into capture."""
    return Path(root) / "capture" / "rotation.json"


def read_rotation(root: Path) -> Dict[str, str]:
    try:
        body = json.loads(rotation_path(root).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    rows = body.get("last") if isinstance(body, dict) else None
    return {str(k): str(v) for k, v in rows.items() if isinstance(v, str)} if isinstance(rows, dict) else {}


def write_rotation(root: Path, day: str, last: Mapping[str, str]) -> Optional[Path]:
    """Replace the ledger (atomic). The collector's morning plan is its one writer."""
    path = rotation_path(root)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps({"schema": "mm.capture_rotation.v1", "day": day, "last": dict(sorted(last.items()))}),
                       encoding="utf-8")
        os.replace(tmp, path)
        return path
    except OSError:
        return None


def read_evaluating(root: Path) -> List[str]:
    """The published hook list (canonical ``EXCHANGE:SYMBOL`` ids, publish order); empty when none was published."""
    try:
        body = json.loads(evaluating_path(root).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    rows = body.get("contracts") if isinstance(body, dict) else None
    return [str(x) for x in rows if isinstance(x, str)] if isinstance(rows, list) else []


def write_evaluating(root: Path, ids: Sequence[str], now: float) -> Path:
    """Replace the hook list (atomic). The collector is its one writer; the next morning plan reads it."""
    path = evaluating_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps({"schema": "mm.capture_evaluating.v1", "contracts": list(ids),
                               "published_at": datetime.fromtimestamp(now, timezone.utc).isoformat()}),
                   encoding="utf-8")
    os.replace(tmp, path)
    return path


class _Conn:
    def __init__(self, index: int, tokens: List[int], key: str = "engine"):
        self.index = index                  # 1, 2, ... (0 is the engine's own connection)
        self.tokens = tokens
        self.key = key                      # T-3408: "engine" (the engine's key) or "other" (the other logged-in key)
        self.port = None
        self.state = "idle"
        self.started_at: Optional[float] = None
        self.next_start = 0.0
        self.attempt = 0
        self.reconnects = 0
        self.ever_connected = False
        self.detail = ""
        self.pending_state: List[tuple] = []
        self.gen = 0                        # the port generation: a late callback of a stopped port is ignored

    def view(self) -> dict:
        return {"connection": self.index, "key": KEY_WORDS[self.key], "account": getattr(self.port, "account", None),
                "state": self.state, "planned": len(self.tokens),
                "subscribed": len(self.subscribed()), "reconnects": self.reconnects, "detail": self.detail[:120]}

    def subscribed(self) -> Set[int]:
        held = getattr(self.port, "subscribed", None)
        return set(held()) if self.state == "connected" and callable(held) else set()


class RawCapture:
    def __init__(self, root: Path, *, raw: bool = True, extra_connections: int = 0, per_connection: int = 0,
                 other_key_connections: int = 0, other_port_factory: Optional[Callable[[], object]] = None,
                 other_ready: Callable[[], bool] = lambda: False,
                 min_free_mb: float = 0.0, max_pending: int = 200_000, silent_after_s: float = 600.0,
                 port_factory: Optional[Callable[[], object]] = None, clock: Callable[[], float] = time.time,
                 in_session: Callable[[float], bool] = lambda _e: False, reconnect=(5.0, 60.0, 0.2),
                 rand: Callable[[], float] = random.random, free_mb=None, threaded: bool = False,
                 budget: Optional[dict] = None, coverage_every_s: float = 300.0):
        self.root = Path(root)
        self.enabled = bool(raw)
        self.extra_connections = max(0, min(2, int(extra_connections)))
        self.other_key_connections = max(0, min(3, int(other_key_connections)))   # T-3408: Kite's 3 on the other key
        self._other_factory = other_port_factory
        self._other_ready = other_ready
        self.main_account: Optional[str] = None
        self.key_moves: List[dict] = []       # T-3856: the engine's key moves (from / to account ids), newest last
        self.per_connection = max(0, min(3000, int(per_connection)))
        self.max_pending = int(max_pending)
        self._clock, self._rand = clock, rand
        self._in_session = in_session
        self._base, self._cap, self._jitter = (float(x) for x in reconnect)
        self.spool = RawSpool(self.root, min_free_mb=min_free_mb, clock=clock, free_mb=free_mb)
        self.health = CaptureHealth(clock, in_session, silent_after_s)
        self._factory = port_factory
        self._lock = threading.Lock()
        self._hlock = threading.Lock()        # health bookkeeping: written by the writer, read by /health
        self._wake = threading.Condition(self._lock)
        self.threaded = bool(threaded)
        self._writer: Optional[threading.Thread] = None
        self._stopping = False
        self._pending: deque = deque()
        self._pending_n = 0
        self.dropped = 0
        self.last_drop_epoch: Optional[float] = None
        self.conns: List[_Conn] = []
        self.universe: List[Instrument] = []
        self.planned = 0
        self.tier_map: Optional[Dict[str, List[int]]] = None
        self.planned_tokens: Set[int] = set()
        self.plan_day: Optional[str] = None
        self.plan_note = "no plan yet"
        self.main_state = "idle"
        self.main_subscribed: Set[int] = set()
        self.main_reconnects = 0
        self._main_seen = False               # the engine's connection has opened since it was last idle / refused
        self.since: Optional[float] = None    # first packet of the day: missing minutes count from here
        self.restart_gap: Optional[dict] = None   # MVP 031: this process started mid-day after an earlier writer
        # T-3302: the tokens held for positions, ideas / Desk cards and lane picks (kept raw forever), and the disk budget
        self.keep = KeepLedger(self.root, clock)
        self.budget_cfg = dict(budget or {})
        self._free_mb = free_mb
        self._budget: Optional[dict] = None
        self._budget_at = -1e18
        self._keep_flushed_at = -1e18
        self.band_map: Dict[int, str] = {}
        self.rotation: Optional[dict] = None
        self.unjudged: Set[int] = set()       # T-3515: BFO contracts; T-3543: judged only inside a verified BSE session
        self.coverage_every_s = float(coverage_every_s)
        self._coverage_at = -1e18

    # -- the plan ----------------------------------------------------------------------------------------------------
    def set_plan(self, day: date, universe: Sequence[Instrument], lists: Sequence[Sequence[Instrument]],
                 note: str = "", tier_map: Optional[Dict[str, List[int]]] = None,
                 other_lists: Sequence[Sequence[Instrument]] = (), band_map: Optional[Dict[int, str]] = None,
                 rotation: Optional[dict] = None) -> None:
        """Install the day's intended universe and per-connection lists (and ``tier_map``, tier -> candidate tokens in
        plan order, for the coverage record). T-3408: ``other_lists`` are the second key's connections. A running pool
        restarts on the new lists. A contract on two lists is refused (never on two keys), and so is a list above Kite's
        3000 instruments per connection. T-3515: ``band_map`` (token -> strike band) for the coverage facts."""
        lists = [list(x) for x in lists if x][: self.extra_connections]
        other = [list(x) for x in other_lists if x][: self.other_key_connections]
        tokens = [i.token for rows in lists + other for i in rows]
        if len(tokens) != len(set(tokens)):
            raise ValueError("a contract is planned on two capture connections")
        if any(len(rows) > KITE_INSTRUMENTS_PER_CONNECTION for rows in lists + other):
            raise ValueError("a capture connection is planned above Kite's 3000 instruments")
        self.stop_pool()
        self.universe = list(universe)
        self.band_map = dict(band_map or {})
        self.rotation = dict(rotation) if rotation else None   # T-3579: today's rotating window (instruments.rotate)
        self.unjudged = {i.token for i in self.universe if i.exchange in UNJUDGED}
        self.conns = [_Conn(n + 1, [i.token for i in rows], key) for n, (key, rows) in
                      enumerate([("engine", r) for r in lists] + [("other", r) for r in other])]
        self.planned = sum(len(c.tokens) for c in self.conns)
        self.tier_map = None if tier_map is None else {k: list(v) for k, v in tier_map.items()}
        self.planned_tokens = {t for c in self.conns for t in c.tokens}
        self.plan_day = day.isoformat()
        self.plan_note = note or f"{self.planned:,} contracts on {len(self.conns)} extra connection(s)"
        tiers = {k: sum(t in self.planned_tokens for t in v) for k, v in (self.tier_map or {}).items()}
        _emit("raw_capture_planned", day=self.plan_day, intended=len(self.universe), planned=self.planned,
              connections=len(self.conns), tiers=tiers)

    # -- writing: every connection's packets -> (bounded queue) -> the raw spool ----------------------------------------
    def record(self, batches: Sequence, conn: int = 0) -> None:
        """Store received batches ``[(recv_epoch, [packet, ...]), ...]`` of connection ``conn`` raw. Threaded (the live
        engine): queued for the writer thread, so no encoding or disk write ever runs on the engine's event loop or
        the ticker thread; otherwise written at once (tests). Never raises."""
        if not self.enabled:
            return
        for epoch, raws in batches:
            if self.threaded:
                self._enqueue(epoch, conn, raws)
            else:
                self._write(epoch, conn, raws)

    def _enqueue(self, epoch: float, conn: int, raws) -> None:
        raws = list(raws)
        with self._lock:
            if self._pending_n + len(raws) > self.max_pending:
                self.dropped += len(raws)                # never silent: counted, and a data failure on System
                self.last_drop_epoch = self._clock()
                return
            self._pending.append((epoch, conn, raws))
            self._pending_n += len(raws)
            self._wake.notify()

    def _write(self, epoch: float, conn: int, raws) -> None:
        try:
            raws = list(raws)
            from .raw_capture import payload
            bodies = [payload(p) for p in raws]          # encoded once: the spool line and the duplicate check
            if self.spool.append(epoch, conn, raws, bodies):
                with self._hlock:
                    self.health.note(epoch, conn, raws, bodies)
                    if self.since is None or datetime.fromtimestamp(self.since, IST).date() != \
                            datetime.fromtimestamp(epoch, IST).date():
                        self._first_of_day(epoch)
        except Exception as exc:                         # bookkeeping must never stop capture
            _emit("raw_capture_record_error", error=type(exc).__name__)

    def _first_of_day(self, epoch: float) -> None:
        """The day's first packet of this process (under ``_hlock``). After a restart the day's spool already holds
        the earlier process's packets: the missing minutes then count from its last write, so the minutes the collector
        was down are recorded as minutes with no update (MVP 031), and the restart itself is named in the health block.
        A first start of the day counts from this packet, as before."""
        day = datetime.fromtimestamp(epoch, IST).date()
        before = self.spool.earlier_write(day)
        if before is not None and before < epoch:
            self.since = before
            self.health.minutes.add(datetime.fromtimestamp(before, IST).strftime("%H:%M"))   # it wrote in that minute
            self.restart_gap = {"day": day.isoformat(), "last_write_epoch": before, "resumed_epoch": epoch}
            _emit("raw_capture_restart_gap", day=day.isoformat(), down_s=round(epoch - before, 1))
        else:
            self.since = epoch
            self.restart_gap = None

    def start_writer(self) -> None:
        """The writer thread (threaded mode): drains the queue into the spool until ``close``."""
        if not self.threaded or (self._writer is not None and self._writer.is_alive()):
            return
        self._stopping = False
        self._writer = threading.Thread(target=self._writer_loop, name="raw-capture-writer", daemon=True)
        self._writer.start()

    def _writer_loop(self) -> None:
        """Event-driven (a condition variable woken by every enqueue), not a timed schedule: it writes what arrives."""
        done = False
        while not done:
            with self._lock:
                while not self._pending and not self._stopping:
                    self._wake.wait(1.0)
                done = self._stopping and not self._pending
            if not done:
                self._drain()
            self.housekeep(self._clock())

    def housekeep(self, now: float, force: bool = False) -> None:
        """T-3302, off the event loop (the writer thread; ``write_coverage`` and ``close`` too): write the keep ledger and
        re-read the disk budget every HOUSEKEEP_EVERY_S. A failure is logged, never raised into capture."""
        if force or now - self._keep_flushed_at >= HOUSEKEEP_EVERY_S:
            self._keep_flushed_at = now
            self.keep.flush()
        if self.universe and self.coverage_every_s > 0 and now - self._coverage_at >= self.coverage_every_s:
            self._coverage_at = now               # T-3515: the session's coverage facts survive a crash mid-day
            self._store_coverage(now)
        if self.budget_cfg and (force or now - self._budget_at >= HOUSEKEEP_EVERY_S):
            self._budget_at = now
            try:
                kwargs = {"free_mb": self._free_mb} if self._free_mb is not None else {}
                self._budget = disk_budget(self.root, outbox=self.budget_cfg.get("outbox"),
                                           keep_sessions=int(self.budget_cfg.get("keep_raw_sessions") or 0),
                                           warn_days=int(self.budget_cfg.get("warn_days") or 30),
                                           act_days=int(self.budget_cfg.get("act_days") or 7),
                                           floor_mb=self.spool.min_free_mb, **kwargs)
            except Exception as exc:
                self._budget = {"level": "check", "lines": [f"the disk budget could not be read ({type(exc).__name__})"]}

    # -- the extra connections (ticker threads -> the same bounded queue) ----------------------------------------------
    def _on_ticks(self, conn: _Conn):
        def on_tick(raws: List[dict]) -> None:
            self._enqueue(self._clock(), conn.index, raws)
        return on_tick

    def _on_state(self, conn: _Conn, gen: int):
        def on_state(state: str, detail: str) -> None:
            with self._lock:
                if conn.gen == gen:
                    conn.pending_state.append((state, detail))
        return on_state

    def _start(self, conn: _Conn, now: float) -> None:
        factory = self._factory if conn.key == "engine" else self._other_factory
        if factory is None:
            conn.state, conn.detail = "idle", "no port factory"
            return
        with self._lock:
            conn.gen += 1
            conn.pending_state = []
        conn.port = factory()
        conn.state, conn.started_at = "connecting", now
        conn.port.start(conn.tokens, self._on_ticks(conn), self._on_state(conn, conn.gen))

    def _stop(self, conn: _Conn) -> None:
        port, conn.port = conn.port, None
        if port is not None:
            try:
                port.stop()
            except Exception as exc:                     # noqa: BLE001
                _emit("raw_capture_stop_error", error=type(exc).__name__)
        conn.started_at = None

    def stop_pool(self) -> None:
        for conn in self.conns:
            self._stop(conn)
            conn.state = "idle"

    def _retry(self, conn: _Conn, now: float, why: str) -> None:
        from .collector import reconnect_delay
        self._stop(conn)
        conn.attempt += 1
        delay = reconnect_delay(conn.attempt, self._base, self._cap, self._jitter, self._rand())
        conn.next_start = now + delay
        conn.detail = why
        _emit("raw_capture_reconnect_scheduled", connection=conn.index, attempt=conn.attempt, delay_s=round(delay, 1))

    def release_key(self, account: str) -> None:
        """Committee review 13 Nov 2026: the engine's connection is about to open on ``account`` (StreamKeys
        .on_engine_move). Every extra connection stops now, before that connection opens, so no key ever holds more than
        Kite's 3 (https://kite.trade/docs/connect/v3/websocket/, retrieved 2026-11-13); the next step restarts each on
        its own key. Never raises."""
        try:
            if account == self.main_account:
                return
            self._engine_key_moved(account)
            self.main_account = account
        except Exception as exc:                         # noqa: BLE001 - the pool must never stop the engine's capture
            _emit("raw_capture_step_error", error=type(exc).__name__)

    def _engine_key_moved(self, account: str) -> None:
        """T-3856: the engine's connection moves from one Kite account's key to another's: every extra connection
        stops (the next step restarts each on its own key), and the move is ONE event naming both accounts (their
        ids, never a key or token), kept for the status (``key_moves``, the newest KEY_MOVES_KEPT)."""
        moved = {"at": datetime.fromtimestamp(self._clock(), timezone.utc).isoformat(),
                 "from_account": self.main_account, "to_account": account}
        self.key_moves = [*self.key_moves, moved][-KEY_MOVES_KEPT:]
        from shared.contracts.kite_session import account_meta
        label = lambda a: account_meta(a)["label"] if a else "no account"   # noqa: E731 - the registered name on screen
        _emit("raw_capture_engine_key_moved", connections=len(self.conns), from_account=self.main_account,
              to_account=account, from_label=label(self.main_account), to_label=label(account))
        for conn in self.conns:
            self._stop(conn)
            conn.state, conn.next_start, conn.attempt = "idle", 0.0, 0

    def step(self, now: float, main_state: str, main_subscribed: Set[int], main_reconnects: int = 0,
             main_account: Optional[str] = None) -> int:
        """One loop step: apply port states, keep the pool running only while the engine's connection is active,
        write up to DRAIN_PER_STEP queued packets. Never raises. Returns packets written. T-3408: ``main_account`` is
        the key the engine's connection runs on; when it changes every extra connection restarts on its key."""
        self.main_state, self.main_subscribed, self.main_reconnects = main_state, set(main_subscribed), main_reconnects
        try:
            if main_account is not None and main_account != self.main_account:
                if self.main_account is not None:
                    self._engine_key_moved(main_account)
                self.main_account = main_account
            if main_state == "connected":
                self._main_seen = True
            elif main_state not in ACTIVE_MAIN_STATES:
                self._main_seen = False                  # idle (quiet market) or an invalid session: start over
            # the extra connections open only after the engine's own has proven the Kite session, and stay up while it
            # reconnects; never before (no handshakes against an expired token)
            active = self.enabled and self._main_seen and main_state in ACTIVE_MAIN_STATES
            for conn in self.conns:
                with self._lock:
                    states, conn.pending_state = conn.pending_state, []
                for state, detail in states:
                    if conn.port is None:
                        continue
                    if state == "connected":
                        if conn.ever_connected:
                            conn.reconnects += 1
                        conn.ever_connected, conn.state, conn.attempt, conn.detail = True, "connected", 0, ""
                    elif state in ("disconnected", "noreconnect", "error", "session_invalid"):
                        conn.state = state
                        self._retry(conn, now, f"{state} {detail}"[:120])
                other_idle = conn.key == "other" and not self._other_ready()
                if not active or other_idle:
                    if conn.port is not None:
                        self._stop(conn)
                    conn.state, conn.next_start = "idle", 0.0
                    if active and other_idle:
                        conn.detail = other_key_idle(self.main_account)
                    continue
                if conn.port is None and now >= conn.next_start:
                    self._start(conn, now)
                elif conn.state == "connecting" and conn.started_at is not None \
                        and now - conn.started_at > CONNECT_TIMEOUT_S:
                    conn.state = "disconnected"
                    self._retry(conn, now, f"no connection after {CONNECT_TIMEOUT_S:.0f} s")
            if self.threaded:
                self.start_writer()                      # (re)started here if it ever died
                return 0
            return self._drain()
        except Exception as exc:                         # the pool must never stop the engine's capture
            _emit("raw_capture_step_error", error=type(exc).__name__)
            return 0

    def _drain(self) -> int:
        written = 0
        while written < DRAIN_PER_STEP:
            with self._lock:
                if not self._pending:
                    break
                epoch, conn, raws = self._pending.popleft()
                self._pending_n -= len(raws)
            self._write(epoch, conn, raws)
            written += len(raws)
        return written

    def pending(self) -> tuple:
        with self._lock:
            oldest = self._pending[0][0] if self._pending else None
            return self._pending_n, oldest

    # -- views -------------------------------------------------------------------------------------------------------
    def subscribed(self) -> Set[int]:
        out = set(self.main_subscribed)
        for conn in self.conns:
            out |= conn.subscribed()
        return out

    def coverage(self, now: float, full: bool = False) -> dict:
        """The coverage record now. ``full`` (the stored record, GET /capture/coverage): the per underlying / expiry /
        strike band groups with their last-seen time and the subscribed and seen contracts by id (T-3515)."""
        day = datetime.fromtimestamp(now, IST).date()
        with self._hlock:
            seen_at = dict(self.health.last_recv) if self.health.day == day.isoformat() else {}
        return coverage(self.universe, self.subscribed(), set(seen_at), day, self.planned, tier_map=self.tier_map,
                        planned_tokens=self.planned_tokens, band_map=self.band_map, last_seen=seen_at, full=full,
                        rotation=self.rotation,
                        limits={"per_connection": self.per_connection, "extra_connections": self.extra_connections,
                                "other_key_connections": self.other_key_connections,
                                "kite_per_connection": KITE_INSTRUMENTS_PER_CONNECTION, "kite_connections_per_key": 3,
                                "source": "https://kite.trade/docs/connect/v3/websocket/ (retrieved 2026-11-14)"})

    def unjudged_at(self, now: float) -> Set[int]:
        """T-3543: the BSE contracts not judged quiet at ``now``: all of them unless the BSE derivatives segment is in
        a verified continuous session (shared.session.bse_fo_in_session True); none while it is. T-3555: inside it, an
        expiring BSE index contract after its own trading end (from 7 Dec 2026: 15:30 on its expiry day,
        shared.session.bse_fo_contract_trading) stays unjudged: it no longer trades, so its silence is not a gap."""
        if not self.unjudged:
            return self.unjudged
        at = datetime.fromtimestamp(now, IST)
        schedule = current_schedule()
        live = shared.session.bse_fo_in_session(at, schedule)
        if live is not True:
            return self.unjudged
        today = at.date().isoformat()
        ended = set()
        for inst in self.universe:
            if inst.token in self.unjudged and inst.expiry == today and is_index(inst.underlying) and \
                    shared.session.bse_fo_contract_trading(at, at.date(), index=True, schedule=schedule) is False:
                ended.add(inst.token)
        return ended

    def stats(self, now: Optional[float] = None) -> dict:
        now = self._clock() if now is None else now
        pending, oldest = self.pending()
        spool = {"appended": self.spool.appended, "write_failures": self.spool.write_failures,
                 "refused_disk": self.spool.refused_disk, "free_mb": self.spool.free_mb,
                 "min_free_mb": self.spool.min_free_mb, "dropped": self.dropped, "pending": pending,
                 "lag_s": None if oldest is None else round(now - oldest, 1),
                 "last_failure_epoch": max([e for e in (self.spool.last_failure_epoch, self.last_drop_epoch)
                                            if e is not None], default=None)}
        # T-3856: the engine's own connection says its account too (the id; None while it is not on a key)
        conns = [{"connection": 0, "key": KEY_WORDS["engine"],
                  "account": self.main_account if self.main_state in ACTIVE_MAIN_STATES else None,
                  "state": self.main_state, "planned": None, "subscribed": len(self.main_subscribed),
                  "reconnects": self.main_reconnects, "detail": "the engine's own connection"}]
        conns += [c.view() for c in self.conns]
        cov = self.coverage(now)
        subscribed = self.subscribed()
        with self._hlock:
            view = self.health.view(now, expected=cov["intended"] + len(self.main_subscribed - {i.token for i in self.universe}),
                                    subscribed=subscribed, connections=conns, spool=spool, since=self.since,
                                    unjudged=self.unjudged_at(now))
        if not self.enabled:
            view.update(level="check", word="Off", text="raw capture is switched off (capture.raw)")
        view["coverage"] = cov
        view["plan"] = {"day": self.plan_day, "note": self.plan_note}
        view["key_moves"] = list(self.key_moves)   # T-3856: each move of the engine's connection to another account's key
        if self.budget_cfg and (self._budget is None or not self.threaded):
            self.housekeep(now)
        budget = self._budget
        if budget is not None:
            # T-3302: the disk budget is a System line; it never hides a data failure (act stays act)
            view["disk_budget"] = budget
            if budget.get("lines"):
                view["checks"] = [*view.get("checks", []), *budget["lines"]]
                if budget.get("level") == "act" and view.get("level") != "act":
                    view.update(level="act", word="Disk nearly full", text="; ".join(budget["lines"]))
                elif view.get("level") == "ok":
                    view["level"] = "check"
        gap = self.restart_gap
        if gap is not None and gap["day"] == view.get("day"):
            last = datetime.fromtimestamp(gap["last_write_epoch"], IST)
            back = datetime.fromtimestamp(gap["resumed_epoch"], IST)
            view["restart_gap"] = {**gap, "from": last.strftime("%H:%M:%S"), "to": back.strftime("%H:%M:%S"),
                                   "down_s": round(gap["resumed_epoch"] - gap["last_write_epoch"], 1)}
            view["checks"] = [*view.get("checks", []), f"restarted: nothing captured from {last:%H:%M:%S} to "
                              f"{back:%H:%M:%S} (those minutes count as minutes with no update)"]
        return view

    def write_coverage(self, now: float) -> Optional[Path]:
        """The day's coverage record, ``capture/coverage-<day>.json`` (atomic), for the review and the archive."""
        self.housekeep(now, force=True)
        return self._store_coverage(now)

    def _store_coverage(self, now: float) -> Optional[Path]:
        """T-3515: the collector is the one writer of ``capture/coverage-<day>.json`` (the full record: groups by
        underlying / expiry / strike band with last-seen times, the subscribed and seen contracts); served read-only by
        GET /capture/coverage and copied by the archive."""
        cov = self.coverage(now, full=True)
        path = coverage_path(self.root, cov["day"])
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".json.tmp")
            tmp.write_text(json.dumps({**cov, "written_at": datetime.fromtimestamp(now, timezone.utc).isoformat()},
                                      indent=1), encoding="utf-8")
            os.replace(tmp, path)
            return path
        except OSError:
            return None

    def close(self) -> None:
        """Stop the extra connections, write what is queued, stop the writer, close the spool file."""
        self.stop_pool()
        writer = self._writer
        with self._lock:
            self._stopping = True
            self._wake.notify_all()
        if writer is not None:
            writer.join(timeout=5.0)                     # a stop must stay inside the container's stop timeout
        if writer is None or not writer.is_alive():
            self._writer = None
            while self.pending()[0]:
                self._drain()
            self.spool.close()
        self.keep.flush()

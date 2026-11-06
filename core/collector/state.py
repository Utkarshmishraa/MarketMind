"""Signal state machine WATCH -> ARMED -> TRIGGERED -> COOLDOWN (T-243, design section 3.6) and its SQLite store.

``step`` is pure and deterministic: it takes the symbol's state and the context of ONE closed 5m bar and returns a NEW
state, the transitions made (each carrying the Conditions that decided it) and the Signal when one triggered. One state
per symbol: CE and PE are mutually exclusive because their macro filters are opposite, and the cooldown applies to both.

Deviations/clarifications (see the T-243 report): a same-bar touch+trigger is two chained transitions in one step;
``emit=False`` advances the state identically but returns ``None`` for the Signal (the TRIGGERED transition reason
carries ``signal_id=...`` so recovery can reconcile with the ``signals`` table).
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
from dataclasses import asdict, dataclass, is_dataclass, replace
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Optional, Sequence

from .rules import Evaluation, evaluate, invalidation_quality, to_ist, window_open
from .types import Bar, Condition, MarketContext, Signal, SymbolState, Transition

SIDES: tuple = ("CE", "PE")


def compute_signal_id(symbol: str, side: str, session: str, ts_open: datetime) -> str:
    """sha256(symbol|side|session|bar5.ts_open)[:16]: deterministic, so a replayed bar yields the same id."""
    raw = f"{symbol}|{side}|{session}|{to_ist(ts_open).isoformat()}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def _config_hash(cfg) -> str:
    h = getattr(cfg, "hash", None)
    if isinstance(h, str):
        return h
    from .config import config_hash  # lazy: a Config-like object without .hash

    return config_hash(cfg)


def _data_block(ctx: MarketContext) -> Optional[str]:
    if ctx.gap_open:
        return "DATA_GAP"
    for sn in (ctx.snaps5[-1] if ctx.snaps5 else None, ctx.snap15, ctx.snap60):
        if sn is None or not sn.warm:
            return "WARMUP"
    return None


def _fresh(symbol: str, session: Optional[str], cooldown_until=None, signals_today: int = 0) -> SymbolState:
    return SymbolState(symbol=symbol, session=session, cooldown_until=cooldown_until, signals_today=signals_today)


def _tr(symbol, at, frm, to, side, reason, conds) -> Transition:
    return Transition(symbol=symbol, at=at, frm=frm, to=to, side=side, reason=reason, conditions=tuple(conds))


def _failing(ev: Evaluation) -> str:
    bad = [c.id for c in ev.conditions if c.ok is not True]
    return ",".join(bad) if bad else "none"


def step(st: SymbolState, ctx: MarketContext, cfg, *, emit: bool = True, token: int = 0
         ) -> tuple[SymbolState, list[Transition], Optional[Signal]]:
    """Advance one symbol by one closed 5m bar. ``token`` is the instrument token placed on the Signal (the context
    does not carry it)."""
    rules = cfg.rules
    ts = to_ist(ctx.ts_close)
    session = ts.date().isoformat()
    sym = ctx.symbol
    new = replace(st)
    out: list[Transition] = []

    # new session: everything resets, cooldown cleared
    if new.session != session:
        if new.session is not None and (new.state != "WATCH" or new.cooldown_until is not None):
            out.append(_tr(sym, ts, new.state, "WATCH", new.side, f"NEW_SESSION {new.session}->{session}", ()))
        new = _fresh(sym, session)

    # COOLDOWN expiry is a pure time rule and is checked before anything else can touch the state
    if new.state == "COOLDOWN":
        if new.cooldown_until is not None and ts >= to_ist(new.cooldown_until):
            out.append(_tr(sym, ts, "COOLDOWN", "WATCH", None,
                           f"COOLDOWN_EXPIRED at {to_ist(new.cooldown_until).strftime('%H:%M')}", ()))
            new.state, new.side, new.reason = "WATCH", None, "cooldown expired"
        else:
            new.reason = f"COOLDOWN until {to_ist(new.cooldown_until).strftime('%H:%M') if new.cooldown_until else '?'}"
        return new, out, None

    # window closed (or not yet open): nothing is armed outside 09:30-14:30
    if not window_open(ctx.ts_close, rules):
        if new.state in ("ARMED", "TRIGGERED"):
            out.append(_tr(sym, ts, new.state, "WATCH", new.side,
                           f"WINDOW_CLOSED bar close {ts.strftime('%H:%M')} outside {rules.window.start}-{rules.window.end}", ()))
            new = replace(new, state="WATCH", side=None, armed_at=None, armed_bars=0, touch_extreme=None, zone_visited=False)
        new.reason = "window closed"
        return new, out, None

    # data quality: unchanged state, no emission
    blocked = _data_block(ctx)
    if blocked:
        new.reason = blocked
        return new, out, None

    def trigger(ev: Evaluation, prev_state: str, arm_transition_done: bool) -> tuple[SymbolState, Optional[Signal]]:
        side = ev.side
        sig_id = compute_signal_id(sym, side, session, ctx.bar5.ts_open)
        cooldown_until = ts + timedelta(minutes=float(rules.cooldown.minutes))
        out.append(_tr(sym, ts, prev_state, "TRIGGERED", side, f"TRIGGER signal_id={sig_id} all conditions true", ev.conditions))
        out.append(_tr(sym, ts, "TRIGGERED", "COOLDOWN", side,
                       f"COOLDOWN until {cooldown_until.strftime('%H:%M')} ({rules.cooldown.minutes:g} min)", ev.conditions))
        after = SymbolState(symbol=sym, state="COOLDOWN", side=None, signals_today=new.signals_today + 1, session=session,
                            cooldown_until=cooldown_until, reason=f"TRIGGERED {side} {sig_id}")
        if not emit:
            return after, None
        atr = ctx.snaps5[-1].atr14
        quality = invalidation_quality(ctx.bar5.c, ev.invalidation, atr)
        dq = {"gap_open": ctx.gap_open, "bar_sources": {"5m": ctx.bar5.source}, "warm": True, "invalidation_quality": quality}
        pf = ctx.prefilter
        if pf is not None:        # T-312 evidence: what the pre-filter saw on the trigger bar
            dq["prefilter"] = {"enabled": bool(pf.get("enabled")), "passed": pf.get("ce" if side == "CE" else "pe") is True,
                               "change_pct": pf.get("change_pct"), "tag": pf.get("tag"),
                               "min_move_pct": pf.get("min_move_pct"), "require_tag": bool(pf.get("require_tag"))}
        sig = Signal(signal_id=sig_id, symbol=sym, token=token, side=side, session=session, trigger_bar=ctx.bar5,
                     trigger_close=ctx.bar5.c, invalidation=ev.invalidation, pdc=ctx.pdc, conditions=ev.conditions,
                     config_hash=_config_hash(cfg),
                     data_quality=dq)
        return after, sig

    if new.state == "WATCH":
        if new.signals_today >= int(rules.cooldown.max_signals_per_symbol_day):
            new.reason = f"MAX_SIGNALS {new.signals_today} reached for {session}"
            return new, out, None
        evs = [evaluate(side, ctx, new, rules) for side in SIDES]
        armed = [e for e in evs if e.arm_ok]
        if len(armed) != 1:
            new.reason = "watching: " + " | ".join(f"{e.side} missing {_failing(e)}" for e in evs)
            return new, out, None
        ev = armed[0]
        out.append(_tr(sym, ts, "WATCH", "ARMED", ev.side,
                       f"ARMED {ev.side}: macro, PDC, EMA44 touch and RSI zone satisfied", ev.conditions))
        new = replace(new, state="ARMED", side=ev.side, armed_at=ts, armed_bars=0, touch_extreme=ev.invalidation,
                      zone_visited=True, reason=f"ARMED {ev.side}")
        if ev.trigger_ok:  # touch and trigger on the same closed bar
            after, sig = trigger(ev, "ARMED", True)
            return after, out, sig
        return new, out, None

    # ARMED
    ev = evaluate(new.side, ctx, new, rules)
    if ev.trigger_ok:
        after, sig = trigger(ev, "ARMED", False)
        return after, out, sig

    side = new.side
    s = 1 if side == "CE" else -1
    sn = ctx.snaps5[-1]
    b = ctx.bar5
    reason: Optional[str] = None
    if ev.macro_ok is not True:
        reason = "macro trend lost" if ev.macro_ok is False else "macro trend unknown"
    elif sn.ema44 is not None and sn.atr14 is not None and \
            s * (b.c - sn.ema44) < -rules.invalidate_below_ema_atr * sn.atr14:
        reason = (f"price invalidated the pullback: close {b.c:,.2f} beyond EMA44 {sn.ema44:,.2f} "
                  f"by more than {rules.invalidate_below_ema_atr:g} ATR")
    elif sn.rsi14 is not None and s * (sn.rsi14 - 50.0) < 0 and \
            ((s > 0 and sn.rsi14 < rules.rsi.disarm_below) or (s < 0 and sn.rsi14 > 100.0 - rules.rsi.disarm_below)):
        reason = f"RSI {sn.rsi14:.1f} beyond the disarm level {rules.rsi.disarm_below:g}"
    elif new.armed_bars + 1 > int(rules.pullback.armed_max_bars):
        reason = f"armed for more than {rules.pullback.armed_max_bars} bars without a trigger"
    if reason is not None:
        out.append(_tr(sym, ts, "ARMED", "WATCH", side, f"DISARMED {side}: {reason}", ev.conditions))
        new = replace(new, state="WATCH", side=None, armed_at=None, armed_bars=0, touch_extreme=None,
                      zone_visited=False, reason=f"disarmed: {reason}")
        return new, out, None

    extreme = ev.invalidation if new.touch_extreme is None else (
        min(new.touch_extreme, b.l) if s > 0 else max(new.touch_extreme, b.h))
    new = replace(new, armed_bars=new.armed_bars + 1, touch_extreme=extreme,
                  zone_visited=new.zone_visited or ev.zone_visited, reason=f"ARMED {side}, waiting: missing {_failing(ev)}")
    return new, out, None


# --------------------------------------------------------------------------------------------- persistence

def connect_db(path: "str | Path") -> sqlite3.Connection:
    """SQLite with WAL and busy_timeout=30000 (same pragmas as the Orchestrator's helpers)."""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(p), timeout=30.0, check_same_thread=False, isolation_level=None)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=30000")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.row_factory = sqlite3.Row
    return conn


def _jsonable(obj: Any) -> Any:
    if isinstance(obj, datetime):
        return obj.isoformat()
    if is_dataclass(obj) and not isinstance(obj, type):
        return {k: _jsonable(v) for k, v in asdict(obj).items()}
    if isinstance(obj, dict):
        return {k: _jsonable(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_jsonable(v) for v in obj]
    return obj


_SCHEMA = """
CREATE TABLE IF NOT EXISTS signals (
    signal_id TEXT PRIMARY KEY,
    session TEXT NOT NULL,
    symbol TEXT NOT NULL,
    side TEXT NOT NULL,
    trigger_ts_open TEXT NOT NULL,
    trigger_ts_close TEXT NOT NULL,
    trigger_close REAL NOT NULL,
    invalidation REAL NOT NULL,
    config_hash TEXT NOT NULL,
    delivery TEXT NOT NULL,
    response_json TEXT,
    payload_json TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
CREATE INDEX IF NOT EXISTS idx_signals_session ON signals(session, symbol);
CREATE TABLE IF NOT EXISTS transitions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session TEXT NOT NULL,
    symbol TEXT NOT NULL,
    at TEXT NOT NULL,
    frm TEXT NOT NULL,
    to_state TEXT NOT NULL,
    side TEXT NOT NULL DEFAULT '',
    reason TEXT NOT NULL,
    conditions_json TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    UNIQUE(symbol, at, frm, to_state, side)
);
CREATE INDEX IF NOT EXISTS idx_transitions_session ON transitions(session, symbol);
"""


# T-2136 / T-2837: one signal record. What ideas received and decided (payload as delivered, would_be, status) is ideas'
# ``engine_signals``; for a signal it recorded, ``signals`` here is the delivery log only (dedupe, cooldown restore after
# a restart, the /health counts, the shadow outcomes), so its two payload columns stay empty. A signal ideas never
# recorded (FAILED, STALE, REFUSED) keeps its payload and reply here: nothing else has them. No schema change: rows
# stored before stay as they are and stay readable; removing the two columns would be a migration of live data.
RECORDED_BY_IDEAS = frozenset({"ACCEPTED", "OBSERVED", "BLOCKED", "DUPLICATE"})


class StateStore:
    """Signals and transitions in ``state/engine.sqlite3``. Idempotent: ids and (symbol, at, from, to, side) are unique,
    so replaying the same bar after a restart cannot create a second signal or duplicate history. Rows are never
    deleted (evidence)."""

    def __init__(self, path: "str | Path", cooldown_minutes: float = 30.0, bar_minutes: int = 5) -> None:
        self.path = Path(path)
        self.cooldown_minutes = float(cooldown_minutes)   # pass cfg.rules.cooldown.minutes
        self.bar_minutes = int(bar_minutes)
        self._lock = threading.Lock()
        self._conn = connect_db(self.path)
        with self._lock:
            self._conn.executescript(_SCHEMA)

    def pragmas(self) -> dict:
        with self._lock:
            return {"journal_mode": self._conn.execute("PRAGMA journal_mode").fetchone()[0],
                    "busy_timeout": self._conn.execute("PRAGMA busy_timeout").fetchone()[0]}

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def record(self, transitions: Sequence[Transition]) -> None:
        if not transitions:
            return
        rows = []
        for t in transitions:
            at = to_ist(t.at)
            rows.append((at.date().isoformat(), t.symbol, at.isoformat(), t.frm, t.to, t.side or "", t.reason,
                         json.dumps(_jsonable(t.conditions), separators=(",", ":"))))
        with self._lock:
            self._conn.execute("BEGIN")
            try:
                self._conn.executemany(
                    "INSERT OR IGNORE INTO transitions(session,symbol,at,frm,to_state,side,reason,conditions_json) "
                    "VALUES (?,?,?,?,?,?,?,?)", rows)
                self._conn.execute("COMMIT")
            except Exception:
                self._conn.execute("ROLLBACK")
                raise

    def save_signal(self, sig: Signal, delivery: str, response: Optional[dict] = None) -> bool:
        """Insert the signal; False (and no change) when ``signal_id`` already exists."""
        close_ts = to_ist(sig.trigger_bar.ts_open) + timedelta(minutes=self.bar_minutes)
        if delivery in RECORDED_BY_IDEAS:
            payload, response = "{}", None
        else:
            payload = json.dumps(_jsonable(sig), separators=(",", ":"))
        with self._lock:
            cur = self._conn.execute(
                "INSERT OR IGNORE INTO signals(signal_id,session,symbol,side,trigger_ts_open,trigger_ts_close,trigger_close,"
                "invalidation,config_hash,delivery,response_json,payload_json) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (sig.signal_id, sig.session, sig.symbol, sig.side, to_ist(sig.trigger_bar.ts_open).isoformat(),
                 close_ts.isoformat(), sig.trigger_close, sig.invalidation, sig.config_hash, delivery,
                 json.dumps(response) if response is not None else None, payload))
            return cur.rowcount == 1


    def has_signal(self, signal_id: str) -> bool:
        with self._lock:
            return self._conn.execute("SELECT 1 FROM signals WHERE signal_id=?", (signal_id,)).fetchone() is not None

    def signals(self, session: str) -> list[dict]:
        with self._lock:
            rows = self._conn.execute("SELECT * FROM signals WHERE session=? ORDER BY trigger_ts_close, signal_id",
                                      (session,)).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["payload"] = json.loads(d.pop("payload_json"))
            rj = d.pop("response_json")
            d["response"] = json.loads(rj) if rj else None
            out.append(d)
        return out

    def transitions(self, session: str, symbol: Optional[str] = None) -> list[dict]:
        q = "SELECT * FROM transitions WHERE session=?" + (" AND symbol=?" if symbol else "") + " ORDER BY at, id"
        with self._lock:
            rows = self._conn.execute(q, (session, symbol) if symbol else (session,)).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["conditions"] = json.loads(d.pop("conditions_json"))
            out.append(d)
        return out

    def today_state(self, session: str) -> dict[str, SymbolState]:
        """Per-symbol state rebuilt from the signals table: signal count and cooldown. ARMED states are rebuilt by
        replaying today's closed 5m bars through ``step(..., emit=False)`` (a COOLDOWN returned here expires inside
        ``step`` by the same time rule, so it can be passed straight in)."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT symbol, COUNT(*) AS n, MAX(trigger_ts_close) AS last_close FROM signals WHERE session=? GROUP BY symbol",
                (session,)).fetchall()
        out: dict[str, SymbolState] = {}
        for r in rows:
            until = datetime.fromisoformat(r["last_close"]) + timedelta(minutes=self.cooldown_minutes)
            out[r["symbol"]] = SymbolState(symbol=r["symbol"], state="COOLDOWN", cooldown_until=until,
                                           signals_today=int(r["n"]), session=session,
                                           reason="restored from signals table")
        return out

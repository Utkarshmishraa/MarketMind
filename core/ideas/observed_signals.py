"""Observed signal-engine signals' bar outcomes (T-333 / T-560 / T-953): every OBSERVED signal of a session (the
``engine_signals`` rows with status ``observed``, written by signal_router) gets its final outcome once the session's time
exit has passed, walked on the underlying's 1-minute Kite bars with the T-300 rules (``evaluate``, the one outcome walk:
T-2989 deleted the collector's unread copy) and stored in the
Orchestrator's own ``observed_signal_outcomes`` table (final rows never change). The strategy register's shadow column
reads them (strategy_register.observed_counts, ``hit_rate``). Still UNPROVEN and observe-only: underlying R, no option
premium, no costs; nothing here approves a signal, creates an idea, sends an alert or touches an order API.

The supervised ``worker`` (api.py lifespan) is the only writer. T-3266 (owner 8 Nov 2026): the live board that showed the
signals with sampled prices (GET /api/ideas/observed-signals, read only by the old Desk), its price-sample worker, its
kept view and its family-readiness block are deleted with the old Desk.
"""
from __future__ import annotations

import asyncio
import json
import logging
import math
from datetime import date, datetime, time as dtime, timedelta, timezone
from typing import Awaitable, Callable, NamedTuple, Sequence

import shared.session
from ideas.clock import IST   # T-1908: the one IST of the decisions engine

_log = logging.getLogger(__name__)
TARGETS_R = (1.0, 1.5)
DEFAULT_EXIT = dtime(14, 30)
OUTCOME_SETTLE = timedelta(minutes=1)   # T-560: the bar ending at the time exit has closed one minute after it
FINAL_OUTCOME = ("COMPLETE", "INVALID_RISK")   # never rewritten; NO_DATA / OPEN are retried on the next pass
OUTCOME_WORKER_S = 300           # T-953: the outcome worker's pass interval
OUTCOME_SESSIONS = 5             # T-953: how many of the latest sessions with an unrecorded signal one pass looks at
MIN_JUDGE_N = 20                 # below this many outcomes the hit rate carries "too few to judge" (as T-471)
_OUTCOME_SCHEMA = """
CREATE TABLE IF NOT EXISTS observed_signal_outcomes (
  signal_id TEXT PRIMARY KEY, session TEXT NOT NULL, symbol TEXT, side TEXT, status TEXT NOT NULL, first_event TEXT,
  hit_1r INTEGER, hit_1_5r INTEGER, r_at_1r REAL, r_at_1_5r REAL, mae_r REAL, mfe_r REAL, r1_minutes REAL,
  stop_minutes REAL, minutes_to_first REAL, bars_walked INTEGER, exit_at TEXT, source TEXT, note TEXT,
  computed_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS observed_signal_outcomes_session ON observed_signal_outcomes(session);
"""


def initialize(live) -> None:
    """T-948: create the outcome table at Orchestrator startup (api.py lifespan), never on a GET."""
    with live.connect() as conn:
        conn.executescript(_OUTCOME_SCHEMA)


_OUTCOME_COLUMNS = ("signal_id", "session", "symbol", "side", "status", "first_event", "hit_1r", "hit_1_5r", "r_at_1r",
                    "r_at_1_5r", "mae_r", "mfe_r", "r1_minutes", "stop_minutes", "minutes_to_first", "bars_walked",
                    "exit_at", "source", "note", "computed_at")


class Bar(NamedTuple):
    ts_open: datetime
    o: float
    h: float
    l: float
    c: float


def to_ist(dt: datetime) -> datetime:
    return dt.astimezone(IST) if dt.tzinfo else dt.replace(tzinfo=IST)


def _finite(x) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def evaluate(side: str, entry: float, stop: float, entry_at: datetime, bars: Sequence[Bar], exit_at: datetime) -> dict:
    """The one walk of an observed signal (T-300 rules; T-2989 deleted the collector's unread copy). ``bars`` are 1m
    bars of the underlying; only those opening in [entry_at, exit_at) are used."""
    out = {"status": "NO_DATA", "first_event": None, "minutes_to_first": None, "stop_minutes": None, "r1_minutes": None,
           "r15_minutes": None, "hit_1r": None, "hit_1_5r": None, "r_at_1r": None, "r_at_1_5r": None, "mae_r": None,
           "mfe_r": None, "risk_points": None, "bars_walked": 0, "exit_at": exit_at.isoformat(), "note": ""}
    long = side == "CE"
    risk = (entry - stop) if long else (stop - entry)
    # T375-F11 (T-2989: carried over from the deleted collector copy, which had it and this one did not): an infinite
    # entry or stop gives an infinite "positive" risk; it is not a level, so never scored
    if not all(_finite(x) for x in (entry, stop)):
        out.update(status="INVALID_RISK", note="entry or stop is not a finite number")
        return out
    out["risk_points"] = round(risk, 4)
    if side not in ("CE", "PE") or not risk > 0:
        out.update(status="INVALID_RISK", note="risk is not positive on the stop side of the entry")
        return out
    walk = sorted((b for b in bars if entry_at <= to_ist(b.ts_open) < exit_at), key=lambda b: to_ist(b.ts_open))
    if not walk:
        out["note"] = "no 1m bars after the signal"
        return out
    t1, t15 = TARGETS_R
    mae = mfe = 0.0
    stop_m = r1_m = r15_m = None
    last = walk[0]
    n = 0

    def mins(b: Bar) -> float:
        return round((to_ist(b.ts_open) - entry_at).total_seconds() / 60.0, 2)

    for b in walk:
        if not all(_finite(x) for x in (b.o, b.h, b.l, b.c)):
            # T375-F12: a NaN / +-inf price is not a reading; nothing is scored, the row stays NO_DATA (retried)
            out.update(bars_walked=n, note=f"1m bar at {to_ist(b.ts_open).strftime('%H:%M')} has a non-finite price: not scored")
            return out
        n += 1
        last = b
        adverse = ((entry - b.l) if long else (b.h - entry)) / risk
        favour = ((b.h - entry) if long else (entry - b.l)) / risk
        mae = max(mae, adverse)
        if adverse >= 1.0:
            stop_m = mins(b)
            break
        mfe = max(mfe, favour)
        if r1_m is None and favour >= t1:
            r1_m = mins(b)
        if r15_m is None and favour >= t15:
            r15_m = mins(b)
    stopped = stop_m is not None
    reached_exit = stopped or to_ist(last.ts_open) + timedelta(minutes=1) >= exit_at
    time_r = None if stopped else ((last.c - entry) if long else (entry - last.c)) / risk
    out.update(bars_walked=n, mae_r=round(mae, 3), mfe_r=round(mfe, 3), stop_minutes=stop_m, r1_minutes=r1_m,
               r15_minutes=r15_m, status="COMPLETE" if reached_exit else "OPEN")
    if not reached_exit:
        out["note"] = "bars end before the time exit and the stop was not hit (data incomplete or session still running)"
    out["hit_1r"] = 1 if r1_m is not None else 0
    out["hit_1_5r"] = 1 if r15_m is not None else 0
    if r1_m is not None:
        out["first_event"], out["minutes_to_first"] = "R1", r1_m
    elif stopped:
        out["first_event"], out["minutes_to_first"] = "STOP", stop_m
    elif reached_exit:
        out["first_event"] = "TIME"
        out["minutes_to_first"] = round((exit_at - entry_at).total_seconds() / 60.0, 2)
    for key, tm, tgt in (("r_at_1r", r1_m, t1), ("r_at_1_5r", r15_m, t15)):
        if tm is not None:
            out[key] = tgt
        elif stopped:
            out[key] = -1.0
        elif reached_exit:
            out[key] = round(time_r, 3)
    return out


def _hhmm_on(day: date, t: dtime) -> datetime:
    return datetime(day.year, day.month, day.day, t.hour, t.minute, tzinfo=IST)


BarsFetch = Callable[[int, datetime, datetime], Awaitable[Sequence[Bar]]]   # (token, start, end) -> closed 1m bars


def hit_rate(rows: Sequence[dict]) -> dict:
    """``observed hit rate (n)``: 1R before the stop over COMPLETE bar outcomes. The rate is always shown with its n;
    below MIN_JUDGE_N it carries "too few to judge"."""
    done = [r for r in rows if r.get("status") == "COMPLETE"]
    n = len(done)
    hits = sum(1 for r in done if r.get("hit_1r") == 1)
    r_values = [r["r_at_1r"] for r in done if isinstance(r.get("r_at_1r"), (int, float))]
    return {"n": n, "hit_1r": hits, "stops": sum(1 for r in done if r.get("first_event") == "STOP"),
            "time_exits": sum(1 for r in done if r.get("first_event") == "TIME"),
            "rate": round(hits / n, 4) if n else None,
            "mean_r_at_1r": round(sum(r_values) / len(r_values), 3) if r_values else None,
            "note": None if n >= MIN_JUDGE_N else f"too few to judge (n={n}, needs {MIN_JUDGE_N})"}


class ObservedSignals:
    """The outcome writer: ``record_outcomes`` (one pass) and its supervised ``worker`` loop."""

    def __init__(self, live, *, window_end: Callable[[], dtime] | None = None, clock: Callable[[], datetime] | None = None,
                 bars_fetch: BarsFetch | None = None) -> None:
        self.live = live
        self.window_end = window_end or (lambda: DEFAULT_EXIT)
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self.bars_fetch = bars_fetch             # T-560: None -> no bar outcomes yet (the worker supplies the source)

    def _rows(self, session: str) -> list[dict]:
        import sqlite3
        try:
            with self.live.connect() as conn:
                rows = conn.execute("SELECT * FROM engine_signals WHERE session=? AND status='observed' "
                                    "ORDER BY bar_open, signal_id", (session,)).fetchall()
        except sqlite3.OperationalError:       # the gateway has not created its table yet: nothing observed
            return []
        return [dict(r) for r in rows]

    @staticmethod
    def _recs(rows: list[dict]) -> list[dict]:
        recs = []
        for row in rows:
            payload = json.loads(row["payload_json"])
            opened = to_ist(datetime.fromisoformat(payload["trigger_bar"]["ts_open"]))
            recs.append({"row": row, "payload": payload, "side": row["side"], "entry": float(payload["trigger_close"]),
                         "stop": float(payload["invalidation"]), "entry_at": opened + timedelta(minutes=5)})
        return recs

    # -- T-560: bar outcomes at the close (sync SQLite, always called through asyncio.to_thread) -----------------------
    def _outcomes(self, session: str | None) -> list[dict]:
        import sqlite3
        try:   # T-948: a read never creates the table (startup does, initialize()); none yet = no outcomes stored
            with self.live.connect() as conn:
                sql = "SELECT * FROM observed_signal_outcomes" + (" WHERE session=?" if session else "")
                return [dict(r) for r in conn.execute(sql, (session,) if session else ())]
        except sqlite3.OperationalError as exc:
            if "no such table" not in str(exc):
                raise
            return []

    def _save_outcomes(self, rows: list[dict]) -> None:
        if not rows:
            return
        with self.live.connect() as conn:
            conn.executescript(_OUTCOME_SCHEMA)
            for row in rows:
                conn.execute(
                    f"INSERT INTO observed_signal_outcomes ({','.join(_OUTCOME_COLUMNS)}) VALUES "
                    f"({','.join('?' * len(_OUTCOME_COLUMNS))}) ON CONFLICT(signal_id) DO UPDATE SET "
                    + ",".join(f"{c}=excluded.{c}" for c in _OUTCOME_COLUMNS[1:])
                    + " WHERE observed_signal_outcomes.status NOT IN ('COMPLETE','INVALID_RISK')",
                    tuple(row.get(c) for c in _OUTCOME_COLUMNS))

    def _pending_sessions(self) -> list[str]:
        """T-953: the latest sessions that still have an observed signal without a final stored outcome."""
        import sqlite3
        try:
            with self.live.connect() as conn:
                rows = conn.execute(
                    "SELECT DISTINCT session FROM engine_signals WHERE status='observed' AND signal_id NOT IN "
                    "(SELECT signal_id FROM observed_signal_outcomes WHERE status IN ('COMPLETE','INVALID_RISK')) "
                    "ORDER BY session DESC LIMIT ?", (OUTCOME_SESSIONS,)).fetchall()
        except sqlite3.OperationalError:       # a table not made yet: nothing to record
            return []
        return [r[0] for r in rows]

    async def _exit_time(self) -> dtime:
        """T-2677: ``window_end()`` (a signal_engine.yaml read) in a worker thread, never on the loop."""
        return await asyncio.to_thread(self.window_end)

    async def _bar_outcomes(self, session: str, recs: list[dict], exit_at: datetime, now: datetime,
                            stored: dict[str, dict], missed: dict[str, int] | None = None) -> list[dict]:
        """Walk the 1m bars of each signal's underlying after the time exit: the final rows not stored yet. A signal
        whose bars are missing, unreadable or incomplete is left for the next pass, never a guessed outcome.
        T-3438: a failed read is counted in ``missed`` (error name -> instruments; the pass logs one line); after a
        PermissionError (Kite not logged in) no further read is tried: each would fail the same way."""
        missed = {} if missed is None else missed
        todo = [r for r in recs if (stored.get(r["row"]["signal_id"]) or {}).get("status") not in FINAL_OUTCOME]
        if not todo or now < exit_at + OUTCOME_SETTLE or self.bars_fetch is None:
            return []
        start = shared.session.fetch_start(date.fromisoformat(session))     # T-492: open from the schedule
        bars_by_token: dict[int, Sequence[Bar] | None] = {}
        stamp = now.astimezone(IST).replace(microsecond=0).isoformat()
        rows = []
        for r in todo:
            sid, token = r["row"]["signal_id"], r["payload"].get("token")
            if not isinstance(token, int) or isinstance(token, bool):
                continue
            if token not in bars_by_token:
                if missed.get(PermissionError.__name__):   # logged out: counted, not read
                    missed[PermissionError.__name__] += 1
                    bars_by_token[token] = None
                    continue
                try:
                    bars_by_token[token] = list(await self.bars_fetch(token, start, exit_at))
                except Exception as exc:  # noqa: BLE001 - Kite down / not logged in: retried on the next pass
                    name = type(exc).__name__
                    missed[name] = missed.get(name, 0) + 1
                    bars_by_token[token] = None
            bars = bars_by_token[token]
            if bars is None:
                continue
            res = evaluate(r["side"], r["entry"], r["stop"], r["entry_at"], bars, exit_at)
            if res["status"] not in FINAL_OUTCOME:
                continue
            rows.append({"signal_id": sid, "session": session, "symbol": r["row"]["symbol"], "side": r["side"],
                         "source": "KITE_1M_BARS", "computed_at": stamp, **res})
        return rows

    async def record_outcomes(self, session: str | None = None) -> int:
        """T-953 worker pass: store the final bar outcomes of each session whose time exit has passed (the latest
        sessions with an unrecorded observed signal, or the one given). Returns how many rows it stored."""
        now = self.clock()
        sessions = [session] if session else await asyncio.to_thread(self._pending_sessions)
        saved = 0
        missed: dict[str, int] = {}
        for day in sessions:
            recs = self._recs(await asyncio.to_thread(self._rows, day))
            if not recs:
                continue
            stored = {o["signal_id"]: o for o in await asyncio.to_thread(self._outcomes, day)}
            rows = await self._bar_outcomes(day, recs, _hhmm_on(date.fromisoformat(day), await self._exit_time()), now,
                                            stored, missed)
            await asyncio.to_thread(self._save_outcomes, rows)
            if rows:
                _log.info("observed_outcomes_recorded session=%s count=%s", day, len(rows))
            saved += len(rows)
        if missed:   # T-3438: one line per pass with the count (no instrument named), retried on the next pass
            _log.warning("observed_outcome_bars_unavailable instruments=%s error=%s", sum(missed.values()),
                         ",".join(sorted(missed)))
        return saved

    async def worker(self, sleep=None, bars_source: Callable[[], BarsFetch | None] | None = None) -> None:
        """Supervised loop (api.py lifespan): record_outcomes every OUTCOME_WORKER_S. ``bars_source`` supplies the
        app's 1m bar fetch when the service was built without one."""
        sleep = sleep or asyncio.sleep
        while True:
            if self.bars_fetch is None and bars_source is not None:
                self.bars_fetch = bars_source()
            try:
                await self.record_outcomes()
            except Exception:  # noqa: BLE001 - one failed pass never stops the loop; retried on the next pass
                _log.warning("observed_outcomes_pass_failed", exc_info=True)
            await sleep(OUTCOME_WORKER_S)

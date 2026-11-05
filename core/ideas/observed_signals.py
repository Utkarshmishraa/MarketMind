"""Observed-signals live board model (T-333 / R-098): every OBSERVED signal-engine signal of a session with its levels and a
LIVE TRACKING block computed on read. Display only: nothing here approves a signal, creates an idea, sends an alert or
touches an order API. The signals are UNPROVEN and observe-only; the board exists so the user can watch the engine's
recommendations play out live (user, 6 Oct 2026).

* Signals come from the Orchestrator's own ``engine_signals`` table (status ``observed``, written by signal_router).
* Tracking uses the engine's loopback ``GET /indicators/{symbol}`` (price.ltp). The engine exposes no 1-minute bar
  endpoint, so the Orchestrator folds the LTP samples it sees into synthetic 1-minute bars (in memory only) and walks them
  with the T-300 rules (copied below, parity-tested against ``collector.outcomes.evaluate`` in tests only: the
  Orchestrator never imports the engine package). Samples are sparse: MAE/MFE and target/stop touches BETWEEN samples
  can be missed, so the block says ``source: LTP_SAMPLES`` and ``partial`` when the first sample is late. The post-close
  T-300 outcome stays the authoritative record.
* T-366 (audit X2): a target touch is only claimed when the samples before it have no gap longer than GAP_MAX_MINUTES;
  otherwise the status is UNCERTAIN (the stop may have been touched between samples). The price is stamped with the time
  it last CHANGED (or the engine's own tick age when it supplies one), never with the reader's clock, and a price that has
  not changed for FROZEN_AFTER_MINUTES is flagged ``stale``.
* Engine unreachable -> ``tracking`` is null with a reason (or the last cached walk marked ``stale``), never invented.
* T-560 (review 9 Oct, F9: all 20 observed signals ended ``SESSION_OVER_NO_SAMPLES``, so observe mode built no evidence):
  once the session's time exit has passed, each signal's outcome is recorded from 1-minute BARS of the underlying (the
  same Kite bars the idea passes use, through an injected ``bars_fetch``), walked with the same T-300 rules, and stored
  in the Orchestrator's own ``observed_signal_outcomes`` table (final rows never change). The board then shows the bar
  outcome instead of an empty EXPIRED, and ``observed_hit_rate`` counts 1R-before-stop over every recorded outcome with
  its n. Still UNPROVEN and observe-only: underlying R, no option premium, no costs; nothing here is approvable.
* T-953 (17 Oct): the GET only computes and shows the bar outcomes; the supervised ``worker`` (``record_outcomes``)
  stores them, so a read never writes.
* T-2616 (1 Nov): the LTP samples are taken by the supervised ``sample_worker`` (``sample_pass``) every ideas.yaml
  monitoring.observed_sample_seconds while the session runs, never by a read (was one sample per read, so the Desk polled
  every 10 s to keep them coming). A read builds from the samples with no price call; the worker publishes
  ``observed_changed`` on the decision events stream only when a signal or an outcome changed.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from datetime import date, datetime, time as dtime, timedelta, timezone
from typing import Any, Awaitable, Callable, NamedTuple, Optional, Sequence
from urllib.parse import quote

import shared.session
from ideas.read_flights import KeptAnswers
from ideas.clock import IST   # T-1908: the one IST of the decisions engine (was a fixed-offset copy here)

_log = logging.getLogger(__name__)
ENGINE_URL_ENV = "SIGNAL_ENGINE_URL"
FAMILY = "INTRADAY_44EMA_PULLBACK"
LABEL = "UNPROVEN · watch only · not trackable"   # owner 18 Oct: no "observe mode" wording on screen
RESEARCH_LABEL = "RESEARCH · SHADOW · watch only · not trackable"   # strategy_lab S01-S03
NOTICE = ("UNPROVEN · watch only · not trackable. Shown so you can watch what the engine would have recommended; "
          "nothing here is an alert, an approval or an order.")
TARGETS_R = (1.0, 1.5)
DEFAULT_EXIT = dtime(14, 30)
MAX_BUCKETS = 500                # minutes kept per signal (a session is 375)
PARTIAL_AFTER_MIN = 2.0          # first sample later than this after the signal close -> extremes before it are unknown
MEMO_SECONDS = 2.0
# T-2301 (perf sweep 30 Oct: observed-signals p95 3.7 s, the Desk's slowest read, ~0.1 s alone when nothing is waited
# on): the built view was kept only MEMO_SECONDS, so every 10 s Desk poll rebuilt it ON the request path, and a build
# waits on other services: one engine LTP call per open symbol in the session, and after the time exit a Kite 1m history
# read (queued on the shared history limiter behind the ideas passes and the night jobs) for every signal whose final
# outcome is not stored yet, retried on every read while the bars are missing. Now (read_flights.KeptAnswers) a view
# younger than SERVE_STALE_SECONDS is answered at once (its own `as_of`, every price with its own time) while ONE
# background build per session replaces it; the samples are still taken by that build, one poll later at most. Only a
# missing or older view (the first read after a quiet spell, a new IST day) is built while the read waits. 30 s = three
# Desk polls (desk-model SOURCES observed 10 s). Technical window, no trading value; observe-only board (never approvable).
SERVE_STALE_SECONDS = 30.0
MEMO_SESSIONS = 3                # T-1194: built views kept in memory for the 3 latest session dates only (today plus the
                                 # two before it); any other session is rebuilt from the store on request, never kept
GAP_MAX_MINUTES = 3              # T-366 (X2a): a sampling gap longer than this before a target touch makes the touch UNCERTAIN
FROZEN_AFTER_MINUTES = 5.0       # T-366 (X2b): a price that has not changed for this long during the session is flagged stale
OUTCOME_SETTLE = timedelta(minutes=1)   # T-560: the bar ending at the time exit has closed one minute after it
FINAL_OUTCOME = ("COMPLETE", "INVALID_RISK")   # never rewritten; NO_DATA / OPEN are retried on the next pass
OUTCOME_WORKER_S = 300           # T-953: the outcome worker's pass interval (the read never stores an outcome)
# T-2941 / T-2963 (5 Nov: observed-signals p95 633 ms, probe 1613 ms at 17:52 after the close): a signal whose final
# outcome could not be walked (Kite 1m history down / not logged in, or the bars not complete yet) made EVERY build -
# each read past the kept window and each sample pass - ask Kite again for every such underlying, queued on the
# shared history limiter while holding the build lock that reads wait on. A read now asks again only after this
# many seconds and says the last reason meanwhile; the worker pass (OUTCOME_WORKER_S) always asks. Technical window.
BARS_RETRY_SECONDS = 120.0


def sample_seconds(params: dict | None = None) -> float:
    """T-2616: ideas.yaml monitoring.observed_sample_seconds (settings registry engine.observed_sample, UNCALIBRATED):
    the sample worker's period. Missing, not a number or not positive: ValueError (no sampling: fail closed)."""
    if params is None:
        from ideas.ideas.params import load_params
        params = load_params()
    value = (params.get("monitoring") or {}).get("observed_sample_seconds")
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
        raise ValueError(f"ideas.yaml monitoring.observed_sample_seconds must be a positive number, got {value!r}")
    return float(value)
OUTCOME_SESSIONS = 5             # T-953: how many of the latest sessions with an unrecorded signal one pass looks at
MIN_JUDGE_N = 20                 # below this many outcomes the hit rate carries "too few to judge" (as T-471)
OUTCOME_STATUS = {"R1": "R1_HIT", "STOP": "STOP", "TIME": "TIME_EXIT"}
HIT_RATE_BASIS = ("1R before the stop on the underlying's 1-minute bars (T-300 rules, ties count the stop); "
                  "no option premium, no costs. UNPROVEN · watch only.")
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


def evaluate(side: str, entry: float, stop: float, entry_at: datetime, bars: Sequence[Bar], exit_at: datetime) -> dict:
    """COPY of collector.outcomes.evaluate (T-300 rules; the Orchestrator may not import the engine). Keep in sync:
    tests/test_t333_observed_signals.py runs both on the same bar series and compares every field."""
    out = {"status": "NO_DATA", "first_event": None, "minutes_to_first": None, "stop_minutes": None, "r1_minutes": None,
           "r15_minutes": None, "hit_1r": None, "hit_1_5r": None, "r_at_1r": None, "r_at_1_5r": None, "mae_r": None,
           "mfe_r": None, "risk_points": None, "bars_walked": 0, "exit_at": exit_at.isoformat(), "note": ""}
    long = side == "CE"
    risk = (entry - stop) if long else (stop - entry)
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


class SampleCache:
    """In-memory LTP samples folded into synthetic 1-minute bars, per signal. Nothing is persisted (a restart loses the
    samples and the block says so through ``partial``).

    T-1194: each signal remembers its session; ``evict_except(today)`` drops every other session's samples at the day
    roll, so the cache holds one session at most (samples are only taken while today's session is live)."""

    def __init__(self) -> None:
        self._session: dict[str, str] = {}                           # id -> session (ISO date) the samples belong to
        self._bars: dict[str, dict[datetime, list[float]]] = {}      # id -> {minute: [o, h, l, c]}
        self._last: dict[str, tuple[float, datetime]] = {}
        self._first: dict[str, datetime] = {}
        self._count: dict[str, int] = {}
        self._changed: dict[str, datetime] = {}                      # id -> when the price value last differed from the one before
        self._tick_age: dict[str, float] = {}                        # id -> the engine's own tick age in seconds, when supplied

    def add(self, signal_id: str, ltp: float, at: datetime, tick_age_s: float | None = None,
            session: str | None = None) -> None:
        at = to_ist(at)
        self._session[signal_id] = session or at.date().isoformat()
        previous = self._last.get(signal_id)
        if previous is None or previous[0] != ltp:
            self._changed[signal_id] = at - timedelta(seconds=tick_age_s) if tick_age_s else at
        if tick_age_s is not None:
            self._tick_age[signal_id] = tick_age_s
        else:
            self._tick_age.pop(signal_id, None)
        minute = at.replace(second=0, microsecond=0)
        buckets = self._bars.setdefault(signal_id, {})
        cur = buckets.get(minute)
        if cur is None:
            buckets[minute] = [ltp, ltp, ltp, ltp]
            if len(buckets) > MAX_BUCKETS:
                del buckets[min(buckets)]
        else:
            cur[1], cur[2], cur[3] = max(cur[1], ltp), min(cur[2], ltp), ltp
        self._last[signal_id] = (ltp, at)
        self._first.setdefault(signal_id, at)
        self._count[signal_id] = self._count.get(signal_id, 0) + 1

    def bars(self, signal_id: str) -> list[Bar]:
        return [Bar(m, *v) for m, v in sorted(self._bars.get(signal_id, {}).items())]

    def last(self, signal_id: str) -> Optional[tuple[float, datetime]]:
        return self._last.get(signal_id)

    def first_at(self, signal_id: str) -> Optional[datetime]:
        return self._first.get(signal_id)

    def price_since(self, signal_id: str) -> Optional[datetime]:
        """When the current price value was first seen (or ticked, if the engine said so)."""
        return self._changed.get(signal_id)

    def tick_age(self, signal_id: str) -> Optional[float]:
        return self._tick_age.get(signal_id)

    def count(self, signal_id: str) -> int:
        return self._count.get(signal_id, 0)

    def ids(self) -> list[str]:
        return list(self._session)

    def evict_except(self, session: str) -> int:
        """Drop the samples of every signal that does not belong to ``session``; returns how many signals went."""
        gone = [sid for sid, day in self._session.items() if day != session]
        for sid in gone:
            for store in (self._session, self._bars, self._last, self._first, self._count, self._changed, self._tick_age):
                store.pop(sid, None)
        return len(gone)


def levels(side: str, entry: float, stop: float) -> dict:
    risk = (entry - stop) if side == "CE" else (stop - entry)
    sign = 1 if side == "CE" else -1
    ok = risk > 0
    return {"entry": entry, "stop": stop, "risk_points": round(risk, 4) if ok else None,
            "target_1r": round(entry + sign * risk * TARGETS_R[0], 4) if ok else None,
            "target_1_5r": round(entry + sign * risk * TARGETS_R[1], 4) if ok else None}


def sampling_gap_minutes(bars: Sequence[Bar], entry_at: datetime, upto_minutes: float | None) -> float:
    """Longest run of minutes with no sample between the signal close and the minute of a target touch (inclusive).
    A touch seen after a long gap proves nothing about what the price did inside the gap."""
    if upto_minutes is None:
        return 0.0
    stamps = [to_ist(b.ts_open) for b in sorted(bars, key=lambda b: b.ts_open)
              if (to_ist(b.ts_open) - entry_at).total_seconds() / 60.0 <= upto_minutes + 1e-9]
    if not stamps:
        return 0.0
    longest, previous = 0.0, None
    for stamp in stamps:
        if previous is not None:
            longest = max(longest, (stamp - previous).total_seconds() / 60.0 - 1.0)
        previous = stamp
    return round(max(0.0, longest), 2)


def track(side: str, entry: float, stop: float, entry_at: datetime, exit_at: datetime, bars: Sequence[Bar],
          last: Optional[tuple[float, datetime]], first_at: Optional[datetime], samples: int, now: datetime,
          price_since: Optional[datetime] = None, tick_age_s: float | None = None) -> dict:
    """The LIVE TRACKING block from the T-300 walk over the sampled bars."""
    res = evaluate(side, entry, stop, entry_at, bars, exit_at)
    if res["status"] == "INVALID_RISK":
        return {"status": "UNTRACKED", "closed": False, "reason": "INVALID_RISK", "note": res["note"]}
    risk = res["risk_points"]
    sign = 1 if side == "CE" else -1
    price = last[0] if last else None
    stopped = res["stop_minutes"] is not None
    r1, r15 = res["r1_minutes"] is not None, res["r15_minutes"] is not None
    timed_out = now >= exit_at
    if res["bars_walked"] == 0:
        status, closed = ("EXPIRED", True) if timed_out else ("WATCHING", False)
    elif r15:
        status, closed = "R15_HIT", True
    elif r1:
        status, closed = "R1_HIT", stopped or timed_out
    elif stopped:
        status, closed = "STOP", True
    elif timed_out:
        status, closed = "TIME_EXIT", True
    else:
        status, closed = "RUNNING", False
    # T-366 (X2a): never claim a target touch across a sampling gap: the stop may have been touched inside it
    hit_at = res["r1_minutes"] if r1 else None
    gap = sampling_gap_minutes(bars, entry_at, hit_at) if (r1 or r15) and not stopped else 0.0
    uncertain = (r1 or r15) and not stopped and gap > GAP_MAX_MINUTES
    if uncertain:
        status, closed = "UNCERTAIN", timed_out
    # T-366 (X2b): the price carries the time it last changed, not the reader's clock; an unchanged price is flagged
    shown_at = price_since if price_since is not None else (last[1] if last else None)
    frozen = bool(not timed_out and shown_at is not None and last is not None
                  and (now - shown_at).total_seconds() / 60.0 > FROZEN_AFTER_MINUTES)
    r_now = None if price is None else round(sign * (price - entry) / risk, 3)
    r_so_far = -1.0 if stopped else r_now
    partial = bool(first_at is not None and (first_at - entry_at).total_seconds() / 60.0 > PARTIAL_AFTER_MIN)
    return {"status": status, "closed": closed, "stopped": stopped, "price_now": price,
            "price_at": shown_at.isoformat() if shown_at else None, "r_so_far": r_so_far, "r_now": r_now,
            "uncertain": bool(uncertain), "sampling_gap_minutes": gap,
            "uncertain_reason": (f"A target touch was seen after a {gap:g}-minute sampling gap; the stop may have been touched first. "
                                 "The post-close outcome is the record.") if uncertain else None,
            "stale": frozen, "stale_reason": (f"Price unchanged for {round((now - shown_at).total_seconds() / 60.0)} minutes: "
                                              "the feed may be frozen. Not a live price.") if frozen else None,
            "mae_r": res["mae_r"], "mfe_r": res["mfe_r"], "r1_minutes": res["r1_minutes"], "r15_minutes": res["r15_minutes"],
            "stop_minutes": res["stop_minutes"],
            "r_at_1r": res["r_at_1r"], "r_at_1_5r": res["r_at_1_5r"],
            "minutes_since_signal": round(max(0.0, (min(now, exit_at) - entry_at).total_seconds() / 60.0), 1),
            "source": "LTP_SAMPLES", "samples": samples, "first_sample_at": first_at.isoformat() if first_at else None,
            "partial": partial,
            "note": ("Sampled prices: touches between samples can be missed; the post-close T-300 outcome is the record."
                     + (" Tracking began after the signal, so earlier extremes are unknown." if partial else ""))}


def _outcome_view(row: dict | None) -> dict | None:
    if row is None:
        return None
    keep = ("status", "first_event", "hit_1r", "hit_1_5r", "r_at_1r", "r_at_1_5r", "mae_r", "mfe_r", "r1_minutes",
            "stop_minutes", "minutes_to_first", "bars_walked", "exit_at", "source", "note", "computed_at")
    return {k: row.get(k) for k in keep}


def _hhmm_on(day: date, t: dtime) -> datetime:
    return datetime(day.year, day.month, day.day, t.hour, t.minute, tzinfo=IST)


def why_line(conditions: list) -> str:
    ok = [str(c.get("label") or c.get("id")) for c in conditions if isinstance(c, dict) and c.get("ok")]
    if not ok:
        return "No condition detail recorded."
    head = "; ".join(ok[:3])
    return head + (f" (+{len(ok) - 3} more)" if len(ok) > 3 else "")


LtpFetch = Callable[[str], Awaitable[Any]]   # symbol -> (ltp, None[, tick_age_s]) | (None, reason_code)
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


SWITCH_SOURCE = "ideas.yaml monitoring.link.engine_families_trackable"


def owner_switches(params: dict | None = None) -> tuple[dict[str, bool], str | None]:
    """T-1034: the owner's per-family switch; only a literal true counts. Unreadable or malformed = every family off,
    with the reason (fails closed)."""
    try:
        if params is None:
            from ideas.ideas.params import load_params
            params = load_params()
        raw = ((params.get("monitoring") or {}).get("link") or {}).get("engine_families_trackable") or {}
        if not isinstance(raw, dict):
            return {}, f"{SWITCH_SOURCE} must be a mapping family -> true/false"
        return {str(k): v is True for k, v in raw.items()}, None
    except (OSError, ValueError, AttributeError) as exc:
        return {}, f"ideas.yaml unreadable: {type(exc).__name__}"


def readiness(outcomes: Sequence[dict], family_of: dict[str, str], statuses: dict[str, str | None],
              switches: dict[str, bool]) -> dict[str, dict]:
    """T-1034 (owner 18 Oct, approve-to-track O-2): per signal family, whether it may become trackable and why not. All
    three are needed: MIN_JUDGE_N+ recorded bar outcomes, a measured verdict (config/family_basis.yaml status
    MEASURED_*), and the owner's switch (SWITCH_SOURCE, off by default). READ SIDE
    ONLY: nothing approves, routes or tracks a signal from this; ``approvable`` stays False on every row."""
    by: dict[str, list[dict]] = {}
    for row in outcomes:
        by.setdefault(family_of.get(row.get("signal_id")) or FAMILY, []).append(row)
    out = {}
    for fam in sorted(set(by) | {k for k, on in switches.items() if on} | {FAMILY}):
        rate = hit_rate(by.get(fam, []))
        status = statuses.get(fam)
        verdict = status if str(status or "").startswith("MEASURED_") else None
        switch = bool(switches.get(fam))
        missing = []
        if rate["n"] < MIN_JUDGE_N:
            missing.append(f"needs {MIN_JUDGE_N} recorded results (has {rate['n']})")
        if verdict is None:
            missing.append(f"no measured backtest verdict (family_basis.yaml status: {status or 'not listed'})")
        if not switch:
            missing.append(f"owner switch off ({SWITCH_SOURCE})")
        out[fam] = {"results": rate["n"], "hit_rate": rate["rate"], "hit_1r": rate["hit_1r"], "stops": rate["stops"],
                    "mean_r_at_1r": rate["mean_r_at_1r"], "family_status": status, "verdict": verdict,
                    "owner_switch": switch, "trackable": not missing, "missing": missing}
    return out


class ObservedSignals:
    def __init__(self, live, *, window_end: Callable[[], dtime] | None = None, clock: Callable[[], datetime] | None = None,
                 ltp_fetch: LtpFetch | None = None, engine_url: str | None = None, timeout: float = 3.0,
                 bars_fetch: BarsFetch | None = None) -> None:
        self.live = live
        self.window_end = window_end or (lambda: DEFAULT_EXIT)
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self.engine_url = engine_url
        self.timeout = timeout
        self.ltp_fetch = ltp_fetch or self._engine_ltp
        self.bars_fetch = bars_fetch             # T-560: None -> no bar outcomes (the board says why)
        self.cache = SampleCache()
        self._lock = asyncio.Lock()
        # T-1194 / T-2301: session -> kept view, at most MEMO_SESSIONS entries (the latest session dates)
        self._kept = KeptAnswers(lambda: time.monotonic(), lambda: MEMO_SECONDS, lambda: SERVE_STALE_SECONDS,
                                 MEMO_SESSIONS, rank=lambda session: session,
                                 on_error=lambda exc: _log.warning("observed_view_rebuild_failed error=%s",
                                                                   type(exc).__name__))
        self._memo = self._kept.kept
        self._today: str | None = None                   # T-1194: the session the sample cache belongs to
        self._computed: dict[str, dict] = {}       # T-953: final bar outcomes a read computed, until the worker stores them
        # T-2941 / T-2963: token -> (monotonic time a READ may ask for its bars again, the reason it has none yet)
        self._bars_wait: dict[int, tuple[float, str]] = {}
        self.monotonic = time.monotonic           # the back-off's clock (tests pin it)
        self._families_memo: tuple[tuple, dict[str, str]] | None = None   # (observed-set stamp, {signal_id: family})
        # T-2616: the sample worker's last pass (session, per-symbol failure reasons, engine state); a read shows them
        self._sampled: dict | None = None
        self._fingerprint: tuple | None = None    # the rows' signals and outcomes after the last pass (not prices)
        self.events = None                         # the decision events bus (api.py): observed_changed on a change

    def _base(self) -> str:
        from ideas.loopback_url import require_loopback
        return require_loopback(self.engine_url or os.environ.get(ENGINE_URL_ENV), "http://127.0.0.1:8005", ENGINE_URL_ENV)

    async def _engine_ltp(self, symbol: str):
        import httpx
        from ideas.loopback_url import service_client, within

        async def call():   # T-1381: shared TLS context (no CA-bundle load on the loop) + a total deadline
            async with service_client(self.timeout) as client:
                reply = await client.get(f"{self._base()}/indicators/{quote(symbol, safe='')}")
                return reply.status_code, (None if reply.status_code == 404 else reply.json())
        try:
            status, body = await within(call(), self.timeout)
            if status == 404:
                return None, "SYMBOL_UNKNOWN"
        except (httpx.HTTPError, ValueError, asyncio.TimeoutError):
            return None, "ENGINE_UNREACHABLE"
        price = (body.get("price") or {}) if isinstance(body, dict) else {}
        ltp = price.get("ltp")
        if isinstance(ltp, (int, float)) and not isinstance(ltp, bool) and ltp > 0:
            age = price.get("tick_age_s")   # the engine does not send one today (X2b); used when it does
            age = float(age) if isinstance(age, (int, float)) and not isinstance(age, bool) and age >= 0 else None
            return float(ltp), None, age
        return None, "NO_LTP"

    def _rows(self, session: str) -> list[dict]:
        import sqlite3
        try:
            with self.live.connect() as conn:
                rows = conn.execute("SELECT * FROM engine_signals WHERE session=? AND status='observed' "
                                    "ORDER BY bar_open, signal_id", (session,)).fetchall()
        except sqlite3.OperationalError:       # the gateway has not created its table yet: nothing observed
            return []
        return [dict(r) for r in rows]

    def _families(self) -> dict[str, str]:
        """T-1034: signal id -> family of every observed signal (all sessions; a handful a day)."""
        import sqlite3
        try:
            with self.live.connect() as conn:
                # T-2941: every build decoded the payload of every observed signal of every session; the family of a
                # stored signal never changes, so they are decoded again only when the set of observed signals moves
                stamp = tuple(conn.execute("SELECT count(*), max(rowid) FROM engine_signals"
                                           " WHERE status='observed'").fetchone())
                if self._families_memo is not None and self._families_memo[0] == stamp:
                    return self._families_memo[1]
                rows = conn.execute("SELECT signal_id, payload_json FROM engine_signals WHERE status='observed'").fetchall()
        except sqlite3.OperationalError:       # the gateway has not created its table yet: nothing observed
            return {}
        families = {r[0]: (json.loads(r[1]) or {}).get("family") or FAMILY for r in rows}
        self._families_memo = (stamp, families)
        return families

    @staticmethod
    def _readiness(outcomes: list[dict], family_of: dict[str, str]) -> dict:
        from ideas.family_evidence import BasisError, load_basis
        try:
            statuses = {k: v.get("status") for k, v in load_basis()["families"].items()}
            basis_error = None
        except BasisError as exc:   # no verdict can be read: every family stays not trackable, and the board says why
            statuses, basis_error = {}, str(exc)
        switches, switch_error = owner_switches()
        return {"min_results": MIN_JUDGE_N, "verdict_source": "core/config/family_basis.yaml status (MEASURED_*)",
                "switch_source": SWITCH_SOURCE, "basis_error": basis_error, "switch_error": switch_error,
                "families": readiness(outcomes, family_of, statuses, switches)}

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

    async def _bar_outcomes(self, session: str, recs: list[dict], exit_at: datetime, now: datetime,
                            stored: dict[str, dict], worker: bool = False) -> tuple[list[dict], dict[str, str]]:
        """Walk the 1m bars of each signal's underlying after the time exit. Computes only (T-953: the read never
        stores; the worker's record_outcomes does). Returns (final rows not yet stored, {signal_id: reason} for
        signals still without one, never a guessed outcome). Final rows are kept in memory until stored, so a read
        after the close fetches the bars once, not on every poll. T-2941 / T-2963: an underlying whose bars a read
        could not get (or got incomplete) is asked again by a read only after BARS_RETRY_SECONDS (the worker pass,
        ``worker``, always asks)."""
        missing: dict[str, str] = {}
        todo = [r for r in recs if (stored.get(r["row"]["signal_id"]) or {}).get("status") not in FINAL_OUTCOME]
        if not todo:
            return [], missing
        if now < exit_at + OUTCOME_SETTLE:
            return [], {r["row"]["signal_id"]: "SESSION_NOT_OVER" for r in todo}
        rows = [self._computed[r["row"]["signal_id"]] for r in todo if r["row"]["signal_id"] in self._computed]
        todo = [r for r in todo if r["row"]["signal_id"] not in self._computed]
        if todo and self.bars_fetch is None:
            return rows, {r["row"]["signal_id"]: "NO_BAR_SOURCE" for r in todo}
        start = shared.session.fetch_start(date.fromisoformat(session))     # T-492: open from the schedule
        bars_by_token: dict[int, Sequence[Bar] | None] = {}
        stamp = now.astimezone(IST).replace(microsecond=0).isoformat()
        for r in todo:
            sid, token = r["row"]["signal_id"], r["payload"].get("token")
            if not isinstance(token, int) or isinstance(token, bool):
                missing[sid] = "NO_INSTRUMENT_TOKEN"
                continue
            wait = self._bars_wait.get((session, token))
            if not worker and wait is not None and self.monotonic() < wait[0]:
                missing[sid] = wait[1]   # T-2941: asked a moment ago and none came: said again, not asked again
                continue
            if token not in bars_by_token:
                try:
                    bars_by_token[token] = list(await self.bars_fetch(token, start, exit_at))
                except Exception as exc:   # Kite down / not logged in: retried after BARS_RETRY_SECONDS, never invented
                    _log.warning("observed_outcome_bars_unavailable token=%s error=%s", token, type(exc).__name__)
                    bars_by_token[token] = None
            bars = bars_by_token[token]
            if bars is None:
                missing[sid] = "BARS_UNAVAILABLE"
                self._bars_wait[(session, token)] = (self.monotonic() + BARS_RETRY_SECONDS, missing[sid])
                continue
            res = evaluate(r["side"], r["entry"], r["stop"], r["entry_at"], bars, exit_at)
            if res["status"] not in FINAL_OUTCOME:
                missing[sid] = f"BARS_{res['status']}"
                self._bars_wait[(session, token)] = (self.monotonic() + BARS_RETRY_SECONDS, missing[sid])
                continue
            self._bars_wait.pop((session, token), None)
            row = {"signal_id": sid, "session": session, "symbol": r["row"]["symbol"], "side": r["side"],
                   "source": "KITE_1M_BARS", "computed_at": stamp, **res}
            rows.append(row)
            self._computed[sid] = row
        return rows, missing

    async def record_outcomes(self, session: str | None = None) -> int:
        """T-953 worker pass: store the final bar outcomes of each session whose time exit has passed (the latest
        sessions with an unrecorded observed signal, or the one given). Returns how many rows it stored."""
        now = self.clock()
        sessions = [session] if session else await asyncio.to_thread(self._pending_sessions)
        saved = 0
        for day in sessions:
            recs = self._recs(await asyncio.to_thread(self._rows, day))
            if not recs:
                continue
            stored = {o["signal_id"]: o for o in await asyncio.to_thread(self._outcomes, day)}
            rows, _ = await self._bar_outcomes(day, recs, _hhmm_on(date.fromisoformat(day), await self._exit_time()), now,
                                               stored, worker=True)
            await asyncio.to_thread(self._save_outcomes, rows)
            for row in rows:
                self._computed.pop(row["signal_id"], None)
            if rows:
                _log.info("observed_outcomes_recorded session=%s count=%s", day, len(rows))
            saved += len(rows)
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

    def _roll(self, today: str) -> None:
        if today != self._today:                 # T-1194: day roll -> only today's samples stay in memory
            self.cache.evict_except(today)       # (under the lock: no build thread reads the cache meanwhile)
            self._today, self._sampled, self._fingerprint = today, None, None

    async def sample_pass(self, now: datetime | None = None) -> bool:
        """T-2616: ONE price sample of every running observed signal of today's session (one engine call per distinct
        symbol), only while prices can move (shared.session.quiet_since) and before the signals' time exit; nothing
        off-market. Then, from the sampled state, whether a signal or an outcome changed since the last pass (never a
        price alone): the decision events bus gets ``observed_changed`` only then. Returns that answer."""
        now = now or self.clock()
        today = to_ist(now).date().isoformat()
        exit_at = _hhmm_on(date.fromisoformat(today), await self._exit_time())
        sampled = None
        if shared.session.quiet_since(now) is None and now < exit_at:
            async with self._lock:   # the stop walks read the sample cache
                self._roll(today)
                recs = await asyncio.to_thread(lambda: self._recs(self._rows(today)))
                wanted = await asyncio.to_thread(lambda: [r for r in recs if r["entry_at"] <= now and not self._stopped(r)])
            got = await self._fetch(wanted)   # the engine calls hold no lock: a read never waits on them
            sampled = (wanted, got)
        async with self._lock:
            self._roll(today)
            if sampled is not None:
                reasons, engine_state = self._apply(*sampled, today, now)
                self._sampled = {"session": today, "reasons": reasons, "engine": engine_state, "at": now.isoformat()}
            body = await self._build(today, today, now)
        fingerprint = tuple((s["id"], s["status"], s["closed"], bool((s.get("tracking") or {}).get("stale")),
                             (s.get("outcome") or {}).get("status"), (s.get("outcome") or {}).get("first_event"))
                            for s in body["signals"])
        changed = self._fingerprint is not None and fingerprint != self._fingerprint
        first = self._fingerprint is None and bool(fingerprint)
        self._fingerprint = fingerprint
        if (changed or first) and self.events is not None:
            self.events.change("observed_changed", [s[0] for s in fingerprint][:50])
        return changed or first

    async def _exit_time(self) -> dtime:
        """T-2677: ``window_end()`` (a signal_engine.yaml read: file read, parse cache, deep copy) in a worker thread.
        Replay of the 4 Nov copy: called on the loop by every sample pass and build, it was ~10 % of the loop's samples
        inside its late wake-ups; live 2 Nov one such config read was the loop's culprit in a 2.2 s stall."""
        return await asyncio.to_thread(self.window_end)

    async def _fetch(self, wanted: list[dict]) -> list[tuple[str, Any]]:
        """One engine price read per distinct symbol of ``wanted``: [(symbol, answer or exception)]."""
        need = sorted({r["row"]["symbol"] for r in wanted})
        got = await asyncio.gather(*(self.ltp_fetch(s) for s in need), return_exceptions=True) if need else []
        return list(zip(need, got))

    def _apply(self, wanted: list[dict], got: list[tuple[str, Any]], session: str,
               now: datetime) -> tuple[dict[str, str], str]:
        """Each price answer added to the sample cache (under the lock); (per-symbol failure reasons, engine state)."""
        reasons: dict[str, str] = {}
        if not got:
            return reasons, "OK"
        ok = False
        for sym, res in got:
            if isinstance(res, BaseException):
                reasons[sym] = "ENGINE_UNREACHABLE"
            elif res[0] is not None:
                ok = True
                age = res[2] if len(res) > 2 and isinstance(res[2], (int, float)) and not isinstance(res[2], bool) else None
                for r in wanted:
                    if r["row"]["symbol"] == sym:
                        self.cache.add(r["row"]["signal_id"], res[0], now, age, session=session)
            else:
                reasons[sym] = res[1] or "NO_LTP"
        return reasons, "OK" if ok else "UNREACHABLE" if "ENGINE_UNREACHABLE" in reasons.values() else "NO_PRICE"

    async def sample_worker(self, sleep=None) -> None:
        """T-2616: supervised loop (api.py lifespan): sample_pass every ideas.yaml monitoring.observed_sample_seconds.
        An unreadable value fails closed (no sampling; retried every minute, logged)."""
        sleep = sleep or asyncio.sleep
        while True:
            try:
                period = await asyncio.to_thread(sample_seconds)   # T-2677: an ideas.yaml read, off the loop
            except ValueError:
                _log.warning("observed_sample_seconds_invalid", exc_info=True)
                period = None
            if period:
                try:
                    await self.sample_pass()
                except Exception:  # noqa: BLE001 - one failed pass never stops the loop; the next pass retries
                    _log.warning("observed_sample_pass_failed", exc_info=True)
            await sleep(period or 60.0)

    async def view(self, session: str | None = None) -> dict:
        now = self.clock()
        today = to_ist(now).date().isoformat()
        session = session or today

        async def build() -> dict:
            async with self._lock:   # one build at a time (the sample cache is written by the sample worker)
                self._roll(today)
                return await self._build(session, today, self.clock())
        # T-1194: views of the MEMO_SESSIONS latest session dates are kept (ISO dates sort by day); an older session's
        # view is returned but not kept. A new IST day is never answered from the day before (hard version).
        _how, out = await self._kept.read(session, today, None, build)
        return out

    def _stopped(self, rec: dict) -> bool:
        bars = self.cache.bars(rec["row"]["signal_id"])
        if not bars:
            return False
        res = evaluate(rec["side"], rec["entry"], rec["stop"], rec["entry_at"], bars, rec["entry_at"] + timedelta(days=1))
        return res["stop_minutes"] is not None

    @staticmethod
    def _recs(rows: list[dict]) -> list[dict]:
        recs = []
        for row in rows:
            payload = json.loads(row["payload_json"])
            opened = to_ist(datetime.fromisoformat(payload["trigger_bar"]["ts_open"]))
            recs.append({"row": row, "payload": payload, "side": row["side"], "entry": float(payload["trigger_close"]),
                         "stop": float(payload["invalidation"]), "entry_at": opened + timedelta(minutes=5)})
        return recs

    def _rows_view(self, recs: list[dict], reasons: dict[str, str], stored: dict[str, dict],
                   bar_missing: dict[str, str], exit_at: datetime, now: datetime, live_day: bool) -> list[dict]:
        """The board's rows, newest first (pure CPU over the build's inputs and the sample cache; a worker thread)."""
        out_rows = []
        for r in recs:
            row, sid = r["row"], r["row"]["signal_id"]
            lv = levels(r["side"], r["entry"], r["stop"])
            sym = row["symbol"]
            tracking: dict | None = None
            reason: str | None = None
            status, closed = "UNTRACKED", False
            if lv["risk_points"] is None:
                reason = "INVALID_RISK"
            elif r["entry_at"] > now:
                status, reason = "WATCHING", "SIGNAL_BAR_NOT_CLOSED"
            else:
                last = self.cache.last(sid)
                if last is None and not live_day:
                    status, closed, reason = "EXPIRED", True, "SESSION_OVER_NO_SAMPLES"
                elif last is None:
                    reason = reasons.get(sym) or "NO_SAMPLES_YET"
                else:
                    tracking = track(r["side"], r["entry"], r["stop"], r["entry_at"], exit_at, self.cache.bars(sid), last,
                                     self.cache.first_at(sid), self.cache.count(sid), now,
                                     price_since=self.cache.price_since(sid), tick_age_s=self.cache.tick_age(sid))
                    status, closed = tracking["status"], tracking["closed"]
                    if sym in reasons:           # older samples exist but this poll failed: say so, never refresh silently
                        tracking["stale"], tracking["reason"] = True, reasons[sym]
                        reason = reasons[sym]
            outcome = stored.get(sid)
            if outcome is not None and outcome.get("status") == "COMPLETE":
                # the post-close bar walk is the record; LTP tracking (if any) stays alongside for comparison
                status, closed = OUTCOME_STATUS.get(outcome.get("first_event"), status), True
                if reason == "SESSION_OVER_NO_SAMPLES":
                    reason = None
            payload = r["payload"]
            out_rows.append({
                "id": sid, "symbol": sym, "label": payload.get("underlying_label") or sym, "side": r["side"],
                "direction": "bullish underlying (CE)" if r["side"] == "CE" else "bearish underlying (PE)",
                "token": payload.get("token"), "signal_at": r["entry_at"].isoformat(), "received_at": row["received_at"],
                **lv, "time_exit_at": exit_at.isoformat(), "family": payload.get("family") or FAMILY,
                "family_status": payload.get("family_status") or "UNPROVEN",
                "label_text": RESEARCH_LABEL if payload.get("family_status") == "RESEARCH" else LABEL, "approvable": False, "why": why_line(payload.get("conditions") or []),
                "config_hash": payload.get("config_hash"), "status": status, "closed": closed,
                "tracking": tracking, "tracking_reason": reason,
                "outcome": _outcome_view(outcome), "outcome_reason": None if outcome else bar_missing.get(sid)})
        out_rows.sort(key=lambda x: (x["signal_at"], x["id"]), reverse=True)           # newest first, stable on ties
        return out_rows

    async def _build(self, session: str, today: str, now: datetime) -> dict:
        # T-2251 (live 29 Oct: observed-signals p95 1.5 s while it answers alone in ~0.1 s, and ~15 Desk reads finishing
        # together at ~1 s): the payload decode, the stop walks, the row assembly and the hit rates over every session
        # ran ON the event loop, so every other read waited for them. They run in worker threads now, in the same order
        # with the same inputs; only the engine price reads and the bar reads (async I/O) stay on the loop. The build
        # lock (view) keeps one build at a time, so no thread reads the sample cache while the loop writes it.
        day = date.fromisoformat(session)
        exit_at = _hhmm_on(day, await self._exit_time())
        live_day = session == today and now < exit_at
        recs = await asyncio.to_thread(lambda: self._recs(self._rows(session)))
        # T-2616: a read never asks for a price: the sample worker (sample_pass) samples every running signal on its
        # cadence; the read shows those samples with the worker's last per-symbol failure reasons and engine state
        sampled = self._sampled if self._sampled and self._sampled.get("session") == session else None
        reasons: dict[str, str] = dict(sampled["reasons"]) if sampled and live_day else {}
        engine_state = (sampled["engine"] if sampled else "NOT_SAMPLED_YET") if live_day and recs else "NOT_NEEDED"
        stored = {o["signal_id"]: o for o in await asyncio.to_thread(self._outcomes, session)}
        computed, bar_missing = await self._bar_outcomes(session, recs, exit_at, now, stored) if recs else ([], {})
        stored.update({row["signal_id"]: row for row in computed})   # shown now, stored by the worker (T-953)
        out_rows = await asyncio.to_thread(self._rows_view, recs, reasons, stored, bar_missing, exit_at, now, live_day)
        counts = {"total": len(out_rows), "running": sum(1 for x in out_rows if not x["closed"]),
                  "closed": sum(1 for x in out_rows if x["closed"])}

        def rates_and_readiness() -> tuple[dict, dict]:
            everything = {o["signal_id"]: o for o in self._outcomes(None)}
            everything = list({**everything, **{row["signal_id"]: row for row in computed}}.values())
            rates = {"basis": HIT_RATE_BASIS, "label": LABEL, "min_judge_n": MIN_JUDGE_N,
                     "all_sessions": hit_rate(everything), "session": hit_rate(list(stored.values()))}
            return rates, self._readiness(everything, self._families())
        rates, ready = await asyncio.to_thread(rates_and_readiness)
        for row in out_rows:   # T-1034: read side only; approvable stays False whatever the readiness says
            row["trackable"] = (ready["families"].get(row["family"]) or {}).get("trackable", False)
        return {"session": session, "as_of": now.astimezone(IST).replace(microsecond=0).isoformat(),
                "family": FAMILY, "family_status": "UNPROVEN", "label": LABEL, "notice": NOTICE, "approvable": False,
                "mode": "observe", "engine": engine_state, "session_live": live_day, "time_exit_at": exit_at.isoformat(),
                "counts": counts, "observed_hit_rate": rates, "readiness": ready, "signals": out_rows}

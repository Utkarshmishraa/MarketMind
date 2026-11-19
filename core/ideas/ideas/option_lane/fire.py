"""Stage 2: which closed candles trigger, judged at every 1-minute close.

* A list or index row (watch.Row): the session's 1-minute bars resampled by the one resampler
  (shared.contracts.engine_bars.resample) into ``option_lane.pick_candle_minutes`` candles anchored on the session's real
  open (shared.session.session_open_at: a Muhurat 14:20 open gives 14:20, 14:25, ... candles). The trigger is the FIRST
  closed candle whose close is beyond the row's level (CE above, PE below). A candle still forming never fires; a closed
  one is final once its last minute is held, a later minute is held, or a minute has passed since it closed.
* A My strategy: my_strategies.scan judges its own candles (unchanged); each signal becomes a trigger.

Entry window from the session schedule, never a clock literal: a list or index candle must close from the first
candle's close to ``min_minutes_left`` before the F&O close; a My strategy keeps its own window
(my_strategies.entry_window). Pure: bars, signals and the schedule are passed in.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

import shared.session
from shared.contracts import engine_bars
from ideas.ideas.lifecycle import stable_id
from ideas.ideas.option_lane.check import DATA, PRICE
from ideas.ideas.option_lane.watch import INDEX, INDEX_EXPANSION, SHOCK, WATCHLIST, Row

_log = logging.getLogger(__name__)   # routed to the central Operations collector by shared.observability

ONE_MINUTE = timedelta(minutes=1)
SETTLE_GRACE = timedelta(minutes=1)   # technical: a closed candle missing its last minute is final after this
MY_STRATEGY = "my_strategy"
SIGN = {"CE": 1, "PE": -1}


@dataclass(frozen=True)
class Window:
    opened: datetime        # the session's continuous open (the candle anchor)
    start: datetime         # the first candle close a trigger may have
    end: datetime           # the last candle close a trigger may have
    close: datetime         # the F&O close (the time test counts to it)


@dataclass(frozen=True)
class Trigger:
    trigger_id: str
    root: str
    side: str
    family: str
    source: str
    level: float | None          # the row's level (None for a My strategy)
    bar_close_at: datetime
    spot: float                  # the trigger candle's close
    invalidation: float          # the underlying level whose break ends the setup (the stop is mapped from it)
    grade: str
    target_level: float | None = None
    signal: dict = field(default_factory=dict, compare=False)   # a My strategy's own signal, as scan gave it


def window(day: date, cfg: dict, schedule: shared.session.Schedule | None = None) -> Window | None:
    """The lane's window on ``day`` from the session owner; None when ``day`` is not a verified session."""
    sched = schedule or shared.session.load()
    opened = shared.session.session_open_at(day, "CM_CAS", sched)
    close_t = sched.close_time(day, "FO")
    close = sched.at(day, close_t) if close_t is not None else None
    if opened is None or close is None:
        return None
    start = opened + timedelta(minutes=cfg["pick_candle_minutes"])
    end = close - timedelta(minutes=cfg["min_minutes_left"])
    return Window(opened, start, end, close) if start <= end else None


def rests_from(day: date, schedule: shared.session.Schedule | None = None) -> datetime | None:
    """T-4064: when the lane's day is over: the 1-minute close after the F&O close's last candle is final (the close
    plus SETTLE_GRACE, see closed_candles), so that last candle is still judged. None: ``day`` has no F&O close."""
    sched = schedule or shared.session.load()
    close_t = sched.close_time(day, "FO")
    close = sched.at(day, close_t) if close_t is not None else None
    return close + SETTLE_GRACE + ONE_MINUTE if close is not None else None


def resting(at: datetime, schedule: shared.session.Schedule | None = None) -> tuple[date | None, datetime | None] | None:
    """T-4064 (live 17 Nov 2026, an ideas restart at 19:32 IST: My strategy setups of the 15:15 candle judged and said
    "270 min late", a sent alert's re-check announced a 14:30 change, 1,410 history reads in an hour): None while the
    lane works (from the session's pre-open, shared.session.session_of, to ``rests_from``); else (the session it rests
    after, the moment it began resting): after the close, overnight, on a weekend or a holiday nothing is scanned,
    read or re-checked until the next session's pre-open. (None, None): the day is not verified (fails closed: rests)."""
    sched = schedule or shared.session.load()
    day = shared.session.session_of(at, sched)
    if day is None:
        return None, None
    end = rests_from(day, sched)
    if day == at.astimezone(shared.session.IST).date() and end is not None and at < end:
        return None
    return day, end


def closed_candles(bars: list, minutes: int, opened: datetime, at: datetime, incomplete: list | None = None) -> list:
    """The final ``minutes`` candles of ``bars`` (1-minute, the session's) closed by ``at``, on the grid from ``opened``.
    ``incomplete`` (T-3491, a list): a final candle with a missing minute goes there instead of the result (the
    collector drops such buckets, market_data bars.py: a gap would leave an earlier minute's close as the candle close);
    None keeps the old rule (a candle missing minutes still counts once final)."""
    step = timedelta(minutes=minutes)
    rows = sorted((b for b in bars if b.ts >= opened and b.ts + ONE_MINUTE <= at), key=lambda b: b.ts)
    newest = rows[-1].ts if rows else None
    out = []
    for bucket in engine_bars.resample(rows, minutes, opened, open_of=lambda b: b.ts, through=at):
        end = bucket.at + step
        if bucket.rows[-1].ts == end - ONE_MINUTE or (newest is not None and newest >= end) or at >= end + SETTLE_GRACE:
            if incomplete is not None and len({b.ts for b in bucket.rows}) < minutes:
                incomplete.append(bucket)
            else:
                out.append(bucket)
    return out


def level_points(bars: list, level: float, side: str, root: str, minutes: int, opened: datetime, at: datetime,
                 since: datetime) -> list[dict]:
    """T-3842: a level signal's own condition on each closed ``minutes`` candle after its candle (``since``: the
    trigger candle's close), oldest first: {at, gap, ref, words}, ``gap`` = the close beyond the level it broke,
    side-signed (CE above, PE below; > 0 holds), ``ref`` the level. A candle missing a minute is no point (T-3491). The
    one hysteresis rule over them is signal_hold.walk. Pure."""
    from ideas.clock import ist_hhmm
    sign, step = SIGN[side], timedelta(minutes=minutes)
    back = "under" if sign > 0 else "over"
    out = []
    for candle in closed_candles(bars, minutes, opened, at, []):
        end = candle.at + step
        if end <= since:
            continue
        close = float(candle.close)
        out.append({"at": end, "gap": sign * (close - level), "ref": level,
                    "words": f"signal gone: {root} closed {close:,.2f} at {ist_hhmm(end)}, back {back} the {level:,.2f}"
                             f" it broke"})
    return out


# T-3491: the liquid underlyings (the evening list and the index roots) trade every minute, so a candle with a missing
# minute is a data gap, never a candle: refused and recorded ('candle incomplete'). A scanner row keeps the old rule.
WHOLE_CANDLE_SOURCES = frozenset({WATCHLIST, INDEX})
_INCOMPLETE_SEEN: set = set()   # (root, side, candle open): each refused candle recorded once, not on every close


def _record_incomplete(row: Row, candle, minutes: int) -> None:
    key = (row.root, row.side, candle.at)
    if key in _INCOMPLETE_SEEN:
        return
    if len(_INCOMPLETE_SEEN) > 10_000:   # one session holds a few hundred at most; never grows without bound
        _INCOMPLETE_SEEN.clear()
    _INCOMPLETE_SEEN.add(key)
    _log.warning("option_lane_candle_incomplete root=%s side=%s candle=%s minutes_held=%d of %d", row.root, row.side,
                 candle.at.isoformat(), len({b.ts for b in candle.rows}), minutes)


# Owner 16 Nov 2026 ("No such restriction from now on for settings"): an index level refused for one of these checks is
# tried again on a later 5-minute close beyond it (was: never that day); T-3703: an evening-list level the same way (13
# Nov PAGEIND put refused 10:20 for regime, never tried again); a scanner row and a My strategy keep their own rule. The
# lane's selection checks, and (T-3692) a trigger the system itself failed: MISSED (decided too late, e.g. bars arrived
# late: 16 Nov SENSEX / BANKEX CE 09:25) or a price / quote read that failed (check.PRICE: 16 Nov NIFTYNXT50 PE 09:30).
# The retry is a NEW candle beyond the level, judged afresh by every gate, so a late or stale read never becomes a late
# alert. A quality refusal (spread, OI, volume, depth, quality, time, contract, levels) or an alert still ends the level
# for the day: those gates stay closed.
MISSED = "MISSED"   # = record.MISSED (record imports this module)
# Review A F-1 (P0, 17 Nov 2026): an alert held for the confirmation step that ended never sent (record.NOT_SENT) is no
# alert: its level is tried again like a price-read failure, never ended for the day by an alert nobody heard
NOT_SENT = "NOT_SENT"   # = record.NOT_SENT
# Review A F-2 (P0, 17 Nov 2026): our own bars read that failed (check.DATA) retries like a price read
RETRIED_AFTER = frozenset({"regime", "qualification", "open_cap", "scenario_off", "daily_list_full", MISSED, PRICE,
                           NOT_SENT, DATA})
# Review A F-2 (live 16 Nov: BANKEX CE 09:45, NIFTYNXT50 PE 10:30 and 14:15 ended "price", no alert all day): a My strategy
# signal that OUR side failed (a quote or bars read, seen late) or whose held alert was never sent is tried again on a
# later candle that still gives the signal; its own rule's refusals (qualification, regime) stay final, as before
# 17 Nov 2026 (watch.PAPER_MODE): a paper decision of a source in paper mode, stored in the lane log as REFUSED with this
# check (record.PAPER_CHECK, the log's state list unchanged). It ends its leg as an alert would, and a source's OWN
# per-session rule counts it as one (TAKEN: the paper record measures what the rule would alert); the lane's budgets
# and caps count ALERTED only, so a paper decision never takes an alerting source's room
PAPER = "paper"
TAKEN = frozenset({"ALERTED", PAPER})
MINE_RETRIED_AFTER = frozenset({MISSED, PRICE, NOT_SENT, DATA})
RETRIED_SOURCES = frozenset({WATCHLIST, INDEX, SHOCK, INDEX_EXPANSION})   # T-3703: the evening list retries like an
# index level; T-3704: a shock (option_lane/shock.py) and an index expansion (option_lane/expansion.py) retry by their
# own rule; here only: no new one while one waits on its read


def _row_id(row: Row, session: date, retry_close: datetime | None) -> str:
    """The trigger id of a level row: its first candle's id as always; a retry adds its own candle close.
    T-3744 / F-15 (fable review A): the id is the session, source, family, root and side and NOT the level: an index level can
    come from the stored day candle or from 1-minute bars (they differ by ticks) and the evening list is re-read, so an id with
    the level made a restart or a rebuilt list alert the same stock and side twice. The level stays a fact of the row."""
    parts = ("option_lane", session.isoformat(), row.source, row.family, row.root, row.side)
    return stable_id(*parts) if retry_close is None else stable_id(*parts, "retry", retry_close.isoformat())


def row_trigger(row: Row, bars: list, at: datetime, win: Window, minutes: int, session: date,
                decided: dict | None = None) -> Trigger | None:
    """The first closed candle of the session beyond ``row.level``, when it closed inside the window; else None.
    T-3491: for a list or index row a candle with a missing minute is never a trigger (candle incomplete, recorded).
    ``decided`` ({trigger id: failed check, or the state when not refused}; record.decided_ids): an INDEX or WATCHLIST row (RETRIED_SOURCES) whose
    first trigger and every retry since were refused for a RETRIED_AFTER check gives the newest closed candle beyond
    the level as a new trigger (owner 16 Nov 2026; the list since T-3703)."""
    sign = SIGN[row.side]
    incomplete: list | None = [] if row.source in WHOLE_CANDLE_SOURCES else None
    candles = closed_candles(bars, minutes, win.opened, at, incomplete)
    for candle in incomplete or []:
        if sign * (candle.close - row.level) > 0:
            _record_incomplete(row, candle, minutes)
    beyond = [c for c in candles if sign * (c.close - row.level) > 0]
    if not beyond:
        return None
    first = beyond[0]
    trigger = _candle_trigger(row, first, minutes, session, win, None)
    if trigger is None or row.source not in RETRIED_SOURCES or decided is None or trigger.trigger_id not in decided:
        return trigger
    retries = [_row_id(row, session, c.at + timedelta(minutes=minutes)) for c in beyond[1:]]
    if any(decided[tid] not in RETRIED_AFTER for tid in [trigger.trigger_id, *retries] if tid in decided):
        return None
    newest = candles[-1]
    if newest is first or sign * (newest.close - row.level) <= 0:
        return None
    return _candle_trigger(row, newest, minutes, session, win, newest.at + timedelta(minutes=minutes))


def _candle_trigger(row: Row, candle, minutes: int, session: date, win: Window,
                    retry_close: datetime | None) -> Trigger | None:
    close_at = candle.at + timedelta(minutes=minutes)
    if not win.start <= close_at <= win.end:
        return None
    return Trigger(_row_id(row, session, retry_close), row.root, row.side, row.family, row.source, row.level, close_at,
                   float(candle.close), float(row.level), row.grade)


def row_triggers(rows: list[Row], bars_of: dict[int, list], at: datetime, win: Window, minutes: int,
                 session: date, decided: dict | None = None) -> list[Trigger]:
    out = []
    for row in rows:
        trigger = row_trigger(row, bars_of.get(row.token) or [], at, win, minutes, session, decided)
        if trigger is not None:
            out.append(trigger)
    return out


def listed_roots(contracts: dict, day: date) -> set[str]:
    """The option roots with at least one contract listed for ``day`` (expiry on or after it) in the catalogue: an
    underlying without one cannot be alerted, so the My strategies never judge it (nothing is recorded)."""
    return {root for root, chain in contracts.items() if any(c.expiry >= day for c in chain or ())}


def _mine_id(signal: dict, retry: int) -> str:
    """A My strategy signal's trigger id: its first as always; a retry adds its number (shock.trigger_id's pattern)."""
    parts = ("option_lane", signal.get("session"), MY_STRATEGY, signal["signal_id"])
    return stable_id(*parts) if retry == 0 else stable_id(*parts, "retry", retry)


def _mine_retry(signal: dict, decided: dict | None) -> int | None:
    """The retry number of this signal's next trigger: 0 when never decided; the first undecided number while every
    decided one failed on our side (MINE_RETRIED_AFTER); None once one was alerted or refused by a check."""
    n = 0
    while decided is not None and (tid := _mine_id(signal, n)) in decided:
        if decided[tid] not in MINE_RETRIED_AFTER:
            return None
        n += 1
    return n


def strategy_triggers(signals: list[dict], grades: dict[str, str], windows: dict[str, tuple | None],
                      decided: dict | None = None, at: datetime | None = None,
                      fresh_closes: int | None = None) -> list[Trigger]:
    """The triggers of my_strategies.scan's signals. ``grades``: family -> its grade label; ``windows``: family -> its
    entry window (my_strategies.entry_window; None: the day cannot say, no trigger). ``decided`` (record.decided_ids):
    review A F-2: a signal whose trigger failed on our side (MINE_RETRIED_AFTER) gives a retry trigger on a later
    candle that still gives it, inside its window and at most ``fresh_closes`` one-minute closes after that candle
    (bounded as fire.row_trigger's retries: a new candle judged afresh by every gate, never a late alert)."""
    out = []
    for signal in signals:
        bar = signal.get("trigger_bar") or {}
        try:
            minutes = int(str(bar["tf"]).rstrip("m"))
            close_at = datetime.fromisoformat(str(bar["ts_open"])) + timedelta(minutes=minutes)
            family = str(signal["family"])
        except (KeyError, TypeError, ValueError):
            continue
        if close_at.tzinfo is None:   # T-3494: a naive time never compares with the window (it aborted the whole close)
            _log.warning("option_lane_signal_naive_time family=%s symbol=%s ts_open=%s", family, signal.get("symbol"),
                         bar.get("ts_open"))
            continue
        span = windows.get(family)
        if span is None or not span[0] < close_at <= span[1]:
            continue
        target = signal.get("target_level")
        # ONE trigger per signal id and session: scan repeats one signal id (one cross) on every later candle of a
        # running trend; the trigger's candle is the first one that gave it (the runner keeps the first seen, and a
        # decided id is never decided again), so a later candle of the same signal adds nothing, unless (review A F-2)
        # the decided ones all failed on our side: then this later candle is a retry
        retry = _mine_retry(signal, decided)
        if retry is None:
            continue
        if retry and at is not None and fresh_closes is not None and (at - close_at).total_seconds() // 60 > fresh_closes:
            continue   # a retry only on a fresh candle: never a late alert from an old one
        out.append(Trigger(_mine_id(signal, retry),
                           str(signal["symbol"]), str(signal["side"]), family, MY_STRATEGY, None, close_at,
                           float(signal["trigger_close"]), float(signal["invalidation"]), grades.get(family, "Not graded"),
                           float(target) if target is not None else None, dict(signal)))
    return out

"""Time-of-day relative volume for the option idea engines (T-876).

The industry definition the signal engine scanner already uses (collector/scanner.py ``build_rvol_profile``): today's
volume compared with the volume at the SAME TIME OF DAY averaged over the last sessions, because intraday volume is
U-shaped (heavy at the open and close) and a bar / session-mean ratio flags every opening bar and misses afternoon surges.
The Orchestrator does not import collector (service boundary; signal_router reads its yaml instead), so the
definition is restated here per time slot (the scanner compares cumulative volume; an entry bar needs its own slot).

Unknown is None with a reason, never the session mean: callers treat None as "not available" and do not pass the gate.
"""
from __future__ import annotations

from bisect import bisect_left
from collections import defaultdict
from dataclasses import dataclass
from functools import lru_cache
from datetime import date, datetime, time

from ideas.ideas.series import IST, Bar
from shared.contracts.engine_bars import CLOCK, bucket_open


@dataclass(frozen=True)
class SlotProfile:
    """Average volume per ``slot_minutes`` time-of-day slot (key: slot start, IST) over ``sessions`` earlier sessions.
    A slot is in ``avg`` only when at least ``min_sessions`` sessions traded in it."""
    slot_minutes: int
    avg: dict
    sessions: int
    min_sessions: int


def slot_of(ts: datetime, slot_minutes: int) -> time:
    """The IST time-of-day slot holding ``ts`` (the clock grid from midnight, T-2988: the one bucket maths)."""
    return bucket_open(ts.astimezone(IST), slot_minutes, CLOCK).time()


# T-1753: every live pass (and each simulated session of it) re-summed the same earlier sessions' 5m volume per slot
# (~32k profiles, 17 s of the T-568 run, mostly the per-bar IST slot conversion). A finished session's bars are frozen
# values, so its slot totals are kept per exact bar tuple, bounded; a changed bar is a new key.
SESSION_SLOTS_CACHE_SIZE = 2048


@lru_cache(maxsize=SESSION_SLOTS_CACHE_SIZE)
def _session_slots(rows: tuple[Bar, ...], slot_minutes: int) -> dict[time, float] | None:
    """Volume per slot of one session's bars (read-only to callers); None when the session has no volume."""
    return _slot_totals(rows, slot_minutes)


def _slot_totals(rows, slot_minutes: int) -> dict[time, float] | None:
    """``_session_slots`` uncached: the one summation both the cache and ``SessionProfiles`` use."""
    if not any((b.volume or 0) > 0 for b in rows):
        return None
    slots: dict[time, float] = defaultdict(float)
    for bar in rows:
        slots[slot_of(bar.ts, slot_minutes)] += float(bar.volume or 0)
    return dict(slots)


def build_slot_profile(history: list[Bar], day: date, slot_minutes: int, sessions: int,
                       min_sessions: int) -> SlotProfile | None:
    """Profile from the bars of sessions BEFORE ``day`` (the last ``sessions`` of them with any volume). None when fewer
    than ``min_sessions`` such sessions are held (unknown, not zero)."""
    return _profile(_by_session(history), day, slot_minutes, sessions, min_sessions)


def _by_session(history: list[Bar]) -> dict[date, tuple[Bar, ...]]:
    by_day: dict[date, list[Bar]] = defaultdict(list)
    for bar in history:
        by_day[bar.session].append(bar)
    return {d: tuple(rows) for d, rows in by_day.items()}


def _profile(by_day: dict[date, tuple[Bar, ...]], day: date, slot_minutes: int, sessions: int,
             min_sessions: int) -> SlotProfile | None:
    per_session = []
    for session in sorted(d for d in by_day if d < day)[-int(sessions):]:
        slots = _session_slots(by_day[session], int(slot_minutes))
        if slots is not None:
            per_session.append(slots)
    return _average(per_session, slot_minutes, min_sessions)


def _average(per_session: list[dict], slot_minutes: int, min_sessions: int) -> SlotProfile | None:
    if len(per_session) < int(min_sessions):
        return None
    avg = {}
    for slot in set().union(*per_session):
        values = [s[slot] for s in per_session if slot in s]
        if len(values) >= int(min_sessions):
            avg[slot] = sum(values) / len(values)
    return SlotProfile(int(slot_minutes), avg, len(per_session), int(min_sessions))


def profile_for(history: list[Bar] | None, day: date, params: dict, slot_minutes: int = 5) -> SlotProfile | None:
    """``build_slot_profile`` with ideas.yaml ``relative_volume`` (top level, or copied into ``staged``)."""
    return profiles_for(history, [day], params, slot_minutes).get(day)


def profiles_for(history: list[Bar] | None, days, params: dict, slot_minutes: int = 5) -> dict[date, SlotProfile | None]:
    """``profile_for`` of each of ``days`` from one grouping of ``history`` (T-1753: a simulated run asked once per
    session, regrouping the whole series each time)."""
    cfg = params.get("relative_volume") or {}
    if not history or "sessions" not in cfg or "min_sessions" not in cfg:
        return {d: None for d in days}   # no bars, or no configuration: unknown, never a guessed window
    by_day = _by_session(history)
    return {d: _profile(by_day, d, slot_minutes, int(cfg["sessions"]), int(cfg["min_sessions"])) for d in days}


class SessionProfiles:
    """T-1753: the backtest engine and the staged replay asked, for every session of a series, ``profile_for`` of the
    flattened bars of the ``relative_volume.sessions`` sessions before it: each ask regrouped those bars by session (an
    IST conversion per bar) and re-hashed every earlier session's bar tuple for the slot cache, the same work for each of
    the next sessions. This holds one series already grouped by session (``by_session``: day -> its bars in time order)
    and sums each session's slots once, for this object's life only (bounded by the series, nothing shared between runs
    or tests). ``profile(day)`` is exactly ``profile_for([bars of the last n sessions before day], day, params)``, with
    n <= 0 (or no ``sessions`` key) unknown, as both callers chose the window."""

    def __init__(self, by_day, params: dict, days=None, slot_minutes: int = 5) -> None:
        self._by_day = by_day
        self._days = sorted(by_day) if days is None else list(days)   # the callers' sorted, unique session list
        cfg = params.get("relative_volume") or {}
        self._sessions = int(cfg.get("sessions") or 0)
        self._min_sessions = int(cfg["min_sessions"]) if "sessions" in cfg and "min_sessions" in cfg else None
        self._slot_minutes = int(slot_minutes)
        self._slots: dict = {}

    def _totals(self, day: date):
        if day not in self._slots:
            self._slots[day] = _slot_totals(self._by_day[day], self._slot_minutes)
        return self._slots[day]

    def profile(self, day: date) -> SlotProfile | None:
        if self._sessions <= 0 or self._min_sessions is None:
            return None   # no window or no configuration: unknown, never a guessed window
        k = bisect_left(self._days, day)
        window = [d for d in self._days[max(0, k - self._sessions):k] if self._by_day[d]]
        if not window:
            return None   # no earlier bars (profile_for of an empty history)
        per_session = [slots for slots in map(self._totals, window) if slots is not None]
        return _average(per_session, self._slot_minutes, self._min_sessions)


class PriorProfiles:
    """T-1753: the live fast pass asked for every armed underlying's profile on every pass (~19k regroupings of the same
    7-day series in the T-568 run), though a profile for ``day`` reads only the sessions before it, which are closed
    Kite bars (the bar cache never holds a forming bar). One profile is kept per key (an instrument token) and reused
    while the bars before ``day`` (count, first and last bar) and the relative_volume configuration are unchanged."""

    def __init__(self) -> None:
        self._memo: dict = {}

    def profile(self, key, history: list[Bar], day: date, params: dict, slot_minutes: int = 5) -> SlotProfile | None:
        """``profile_for(history, day, params)``; ``history`` sorted by time (the bar cache's order)."""
        cut = bisect_left(history, datetime.combine(day, time(0), IST), key=lambda b: b.ts)
        prior = history[:cut]
        cfg = params.get("relative_volume") or {}
        mark = (day, slot_minutes, cfg.get("sessions"), cfg.get("min_sessions"), len(prior),
                (prior[0].ts, prior[-1].ts, prior[-1].volume) if prior else None)
        hit = self._memo.get(key)
        if hit is not None and hit[0] == mark:
            return hit[1]
        made = profile_for(prior, day, params, slot_minutes)
        self._memo[key] = (mark, made)
        return made


def relative_volume(volume: float, slot: time, profile: SlotProfile | None) -> tuple[float | None, str | None]:
    """(ratio, None) or (None, reason). Never falls back to another baseline."""
    if profile is None:
        return None, "time-of-day relative volume unavailable: not enough earlier sessions of intraday volume"
    base = profile.avg.get(slot)
    if base is None or base <= 0:
        return None, f"time-of-day relative volume unavailable: no {slot:%H:%M} volume history"
    return volume / base, None


def describe(profile: SlotProfile, slot: time) -> str:
    return f"the {slot:%H:%M} average of the last {profile.sessions} sessions"

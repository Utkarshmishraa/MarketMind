"""Time-of-day volume slots (T-876): the volume at the SAME TIME OF DAY averaged over earlier sessions, because intraday
volume is U-shaped (heavy at the open and close). The setup evaluator (shared.contracts.setup_evaluator) builds its
usual-volume profile with it. Unknown is None, never the session mean. A bar is anything with ``ts`` (aware), ``volume``
and ``session`` (shared.contracts.bar.Bar). T-3503: moved here from ideas.ideas.rvol with the evaluator (pure, no service
package).
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from functools import lru_cache
from datetime import date, datetime, time

from typing import Any

from shared.contracts.engine_bars import CLOCK, bucket_open
from shared.session import IST

Bar = Any   # shared.contracts.bar.Bar or any bar with ts / volume / session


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



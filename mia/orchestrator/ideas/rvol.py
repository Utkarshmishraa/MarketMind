"""Time-of-day relative volume for the option idea engines (T-876).

The industry definition the signal engine scanner already uses (signal_engine/scanner.py ``build_rvol_profile``): today's
volume compared with the volume at the SAME TIME OF DAY averaged over the last sessions, because intraday volume is
U-shaped (heavy at the open and close) and a bar / session-mean ratio flags every opening bar and misses afternoon surges.
The Orchestrator does not import signal_engine (service boundary; signal_router reads its yaml instead), so the
definition is restated here per time slot (the scanner compares cumulative volume; an entry bar needs its own slot).

Unknown is None with a reason, never the session mean: callers treat None as "not available" and do not pass the gate.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, time

from orchestrator.ideas.series import IST, Bar


@dataclass(frozen=True)
class SlotProfile:
    """Average volume per ``slot_minutes`` time-of-day slot (key: slot start, IST) over ``sessions`` earlier sessions.
    A slot is in ``avg`` only when at least ``min_sessions`` sessions traded in it."""
    slot_minutes: int
    avg: dict
    sessions: int
    min_sessions: int


def slot_of(ts: datetime, slot_minutes: int) -> time:
    local = ts.astimezone(IST)
    minute = (local.hour * 60 + local.minute) // slot_minutes * slot_minutes
    return time(minute // 60, minute % 60)


def build_slot_profile(history: list[Bar], day: date, slot_minutes: int, sessions: int,
                       min_sessions: int) -> SlotProfile | None:
    """Profile from the bars of sessions BEFORE ``day`` (the last ``sessions`` of them with any volume). None when fewer
    than ``min_sessions`` such sessions are held (unknown, not zero)."""
    by_day: dict[date, list[Bar]] = defaultdict(list)
    for bar in history:
        if bar.session < day:
            by_day[bar.session].append(bar)
    per_session = []
    for session in sorted(by_day)[-int(sessions):]:
        rows = by_day[session]
        if not any((b.volume or 0) > 0 for b in rows):
            continue
        slots: dict[time, float] = defaultdict(float)
        for bar in rows:
            slots[slot_of(bar.ts, slot_minutes)] += float(bar.volume or 0)
        per_session.append(slots)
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
    if not history:
        return None
    cfg = params.get("relative_volume") or {}
    if "sessions" not in cfg or "min_sessions" not in cfg:
        return None   # no configuration: unknown, never a guessed window
    return build_slot_profile(history, day, slot_minutes, int(cfg["sessions"]), int(cfg["min_sessions"]))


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

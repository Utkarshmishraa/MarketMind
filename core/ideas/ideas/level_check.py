"""T-335: coherence of an idea's INITIAL levels (data integrity, not a trading rule; no threshold is involved).

A long (BUY) idea needs stop < entry < first target; a short (SELL) idea the mirror. Option ideas are premium BUYs.
The stored ``stop`` of an option idea is the CURRENT stop: after target 1 it is moved to cost (== entry) and later
to a target (> entry), which is the intended trailing exit and not an error. Validity is therefore judged on the
stop in force at entry (``exit_state.initial_stop``, else the entry event's recorded stop), never on the trailed one.
Read-only helpers; stored rows are never rewritten.
"""
from __future__ import annotations

ENTRY_TYPES = ("IDEA", "ACTIVATED", "NEW_IDEA")   # events at which an entry is announced / the position opens
UNPRICED = "LEVELS_NOT_PRICED"


def _num(value) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number == number and abs(number) != float("inf") else None


def levels_issue(side: str | None, entry, stop, targets=None) -> str | None:
    """None when the levels are coherent, else a short code (see below)."""
    entry, stop = _num(entry), _num(stop)
    if entry is None or entry <= 0:
        return "ENTRY_MISSING_OR_NOT_POSITIVE"
    if stop is None or stop <= 0:
        return "STOP_MISSING_OR_NOT_POSITIVE"
    long = str(side or "BUY").upper() != "SELL"
    if long and stop >= entry:
        return "STOP_NOT_BELOW_ENTRY"
    if not long and stop <= entry:
        return "STOP_NOT_ABOVE_ENTRY"
    first = _num((targets or [None])[0])
    if first is not None and (first <= entry if long else first >= entry):
        return "TARGET_ON_WRONG_SIDE_OF_ENTRY"
    return None


def annotate_levels(idea: dict) -> dict:
    """Add ``levels_valid`` / ``levels_issue`` / ``initial_stop`` / ``stop_trailed`` to an idea dict (read time)."""
    events = [e for e in idea.get("events") or [] if not e.get("void_reason")]
    # a second lifecycle (cycle 2) replaces the idea's levels: the LAST entry event is the one the stored levels follow
    entry_ev = next((e for e in reversed(events) if e.get("type") in ENTRY_TYPES), None)
    detail = (entry_ev or {}).get("detail") or {}
    initial = _num((idea.get("exit_state") or {}).get("initial_stop"))
    if initial is None:
        initial = _num(detail.get("stop"))
    if initial is None:
        initial = _num(idea.get("stop"))
    entry = _num((entry_ev or {}).get("price")) or _num(idea.get("entry"))
    targets = detail.get("targets") or idea.get("targets") or []
    unpriced = entry_ev is None and not (_num(idea.get("entry")) or 0) > 0
    issue = UNPRICED if unpriced else levels_issue(idea.get("side"), entry, initial, targets)
    current = _num(idea.get("stop"))
    idea["levels_valid"] = issue is None
    idea["levels_issue"] = issue
    idea["initial_stop"] = initial
    idea["stop_trailed"] = bool(current is not None and initial is not None and current != initial)
    return idea

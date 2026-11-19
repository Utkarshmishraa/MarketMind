"""T-335: coherence of an idea's INITIAL levels (data integrity, not a trading rule; no threshold is involved).

A long (BUY) idea needs stop < entry < first target; a short (SELL) idea the mirror. Option ideas are premium BUYs.
The stored ``stop`` of an option idea is the CURRENT stop: after target 1 it is moved to cost (== entry) and later
to a target (> entry), which is the intended trailing exit and not an error. Validity is therefore judged on the
stop in force at entry (``exit_state.initial_stop``, else the entry event's recorded stop), never on the trailed one.
Read-only helpers; stored rows are never rewritten.
"""
from __future__ import annotations
from shared.contracts.event_kinds import TERMINAL_EVENT_KINDS, target_number
from shared.contracts.idea_store_read import IDEA_TERMINAL_STATUS
from shared.contracts.numeric import to_float

ENTRY_TYPES = ("IDEA", "ACTIVATED", "NEW_IDEA")   # events at which an entry is announced / the position opens
UNPRICED = "LEVELS_NOT_PRICED"


def levels_issue(side: str | None, entry, stop, targets=None) -> str | None:
    """None when the levels are coherent, else a short code (see below)."""
    entry, stop = to_float(entry), to_float(stop)
    if entry is None or entry <= 0:
        return "ENTRY_MISSING_OR_NOT_POSITIVE"
    if stop is None or stop <= 0:
        return "STOP_MISSING_OR_NOT_POSITIVE"
    long = str(side or "BUY").upper() != "SELL"
    if long and stop >= entry:
        return "STOP_NOT_BELOW_ENTRY"
    if not long and stop <= entry:
        return "STOP_NOT_ABOVE_ENTRY"
    first = to_float((targets or [None])[0])
    if first is not None and (first <= entry if long else first >= entry):
        return "TARGET_ON_WRONG_SIDE_OF_ENTRY"
    return None


ENDED_STATUS = IDEA_TERMINAL_STATUS | TERMINAL_EVENT_KINDS   # a stored status, or the exit kind a list shows as the status
STOP_MOVE_EVENTS = ("STOP_TRAILED", "STOP_TO_COST", "TRAIL_MOVED")


def _entry_event(idea: dict) -> dict | None:
    events = [e for e in idea.get("events") or [] if isinstance(e, dict) and not e.get("void_reason")]
    # a second lifecycle (cycle 2) replaces the idea's levels: the LAST entry event is the one the stored levels follow
    return next((e for e in reversed(events) if e.get("type") in ENTRY_TYPES), None)


def _moves_stop(event: dict) -> bool:
    """An event that moved the idea's stop: a trail step, the stop to cost, a target hit (the ladder)."""
    kind = str(event.get("type") or "")
    return kind in STOP_MOVE_EVENTS or target_number(kind) is not None


def stop_pair(idea: dict) -> dict:
    """THE one reading of an idea's stop (owner 19 Nov 2026: Ask said 1,359.30 while the Ideas card said 1,167.30 for one
    idea): the two stored stops of an idea, named once.

    * ``stop_now``: the stop in force now (the stored ``stop``: the trailed one when it moved, the ladder after a target);
    * ``stop_initial``: the stop at entry (``exit_state.initial_stop``, else the entry event's stop, else the first
      trail's ``previous_stop``, else the stop itself: an idea that never trailed has one stop);
    * ``stop_trailed``: they differ; ``stop_moved_at``: the ISO time of the event that last moved the stop;
      ``stop_reason``: ``STOP_TO_COST`` when that move put the stop at the entry price (T-4255), else None;
    * ``ended_at``: the time of an ended idea's last event (its status is final), else None.
    Reads the idea dict as stored or listed (events need ``type`` and ``at``; ``detail`` only for the stop at entry
    fallbacks). Pure; nothing is rewritten. Every surface that names an idea's stop (the Ideas card and its case, Ask, the
    alert rail card, the AI note's evidence) reads this and says it the same way (``stop_words``)."""
    events = [e for e in idea.get("events") or [] if isinstance(e, dict) and not e.get("void_reason")]
    now = to_float(idea.get("stop"))
    initial = to_float((idea.get("exit_state") or {}).get("initial_stop"))
    if initial is None:
        initial = to_float(((_entry_event(idea) or {}).get("detail") or {}).get("stop"))
    if initial is None:
        initial = next((p for p in (to_float((e.get("detail") or {}).get("previous_stop")) for e in events
                                    if e.get("type") == "STOP_TRAILED") if p is not None), None)
    if initial is None:
        initial = now
    trailed = bool(now is not None and initial is not None and now != initial)
    mover = next((e for e in reversed(events) if _moves_stop(e)), None) if trailed else None
    moved = (mover or {}).get("at")
    # T-4255: why the stop last moved: the stop to cost (the entry price: a stop that no longer loses money) or a trail step
    reason = (str((mover.get("detail") or {}).get("reason") or "") or str(mover.get("type") or "")) if mover else None
    ended = events[-1].get("at") if events and str(idea.get("status") or "").upper() in ENDED_STATUS else None
    return {"stop_now": now, "stop_initial": initial, "stop_trailed": trailed, "stop_moved_at": moved,
            "stop_reason": "STOP_TO_COST" if reason == "STOP_TO_COST" else None, "ended_at": ended}


def ended_levels(idea: dict) -> dict | None:
    """T-4231 (live 19 Nov 2026: eleven 'Ended' Desk rows with an empty Levels card): what an ended idea keeps on its Desk row, read
    from the idea as stored: ``entry`` (the entry event's price, else the stored one), ``stop`` and ``stop_note`` (the final stop
    and where it started: stop_pair + shared.contracts.stop_words), ``targets`` [{price, reached}] (a target is reached when a
    TARGET_n_HIT event of the idea says so). None when the idea has no levels at all. Pure; nothing is rewritten."""
    from shared.contracts.stop_words import stop_note
    events = [e for e in idea.get("events") or [] if isinstance(e, dict) and not e.get("void_reason")]
    entry_ev = _entry_event(idea)
    entry = to_float((entry_ev or {}).get("price")) or to_float(idea.get("entry"))
    pair = stop_pair(idea)
    reached = {target_number(str(e.get("type") or "")) for e in events} - {None}
    targets = [{"price": p, "reached": i + 1 in reached} for i, p in enumerate(to_float(t) for t in idea.get("targets") or [])
               if p is not None and p > 0]
    stop = pair["stop_now"] if isinstance(pair["stop_now"], (int, float)) and pair["stop_now"] > 0 else None
    entry = entry if entry is not None and entry > 0 else None
    if entry is None and stop is None and not targets:
        return None
    return {"entry": entry, "stop": stop, "stop_note": stop_note(pair), "targets": targets}


def annotate_levels(idea: dict) -> dict:
    """Add ``levels_valid`` / ``levels_issue`` / ``initial_stop`` / ``stop_trailed`` / ``stop_moved_at`` to an idea dict (read time)."""
    entry_ev = _entry_event(idea)
    detail = (entry_ev or {}).get("detail") or {}
    pair = stop_pair(idea)
    initial = pair["stop_initial"]
    entry = to_float((entry_ev or {}).get("price")) or to_float(idea.get("entry"))
    targets = detail.get("targets") or idea.get("targets") or []
    unpriced = entry_ev is None and not (to_float(idea.get("entry")) or 0) > 0
    issue = UNPRICED if unpriced else levels_issue(idea.get("side"), entry, initial, targets)
    idea["levels_valid"] = issue is None
    idea["levels_issue"] = issue
    idea["initial_stop"] = initial
    idea["stop_trailed"] = pair["stop_trailed"]
    idea["stop_moved_at"] = pair["stop_moved_at"]
    return idea

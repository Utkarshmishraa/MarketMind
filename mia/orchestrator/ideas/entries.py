"""Entry-event timeliness of the live passes: the entry event types, LATE labels and the T-1339 missed-entry
gate (T-1499: moved from ideas/service.py unchanged)."""
from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import datetime

from orchestrator import clock as clk
from orchestrator.ideas.lifecycle import Idea
from orchestrator.ideas.messages import LATE_DETAIL_KEY, MISSED_DETAIL_KEY
from orchestrator.ideas.series import IST

_log = logging.getLogger(__name__)
IDEA_ENTRY_EVENTS = {"IDEA", "ACTIVATED", "NEW_IDEA"}


DEFAULT_MAX_ENTRY_AGE_MINUTES = 15.0   # T-1339: = settings_registry rules.max_entry_age default (UNCALIBRATED)


def max_entry_age_s(params: dict) -> float:
    """T-1339: config/ideas.yaml monitoring.max_entry_age_minutes in seconds (UNCALIBRATED: 3 x 5-minute bar, a lead
    decision, no primary source). A missing or unreadable value is the registry default, never "no limit"."""
    raw = (params.get("monitoring") or {}).get("max_entry_age_minutes") if isinstance(params, dict) else None
    try:
        minutes = float(raw)
    except (TypeError, ValueError):
        minutes = float("nan")
    if not minutes > 0:   # NaN, zero or negative
        _log.warning("idea_max_entry_age_invalid value=%r default_minutes=%s", raw, DEFAULT_MAX_ENTRY_AGE_MINUTES)
        minutes = DEFAULT_MAX_ENTRY_AGE_MINUTES
    return minutes * 60


def _age_text(seconds: float) -> str:
    return f"{seconds:.0f} s" if seconds < 120 else f"{seconds / 60:.0f} min"


def label_late_entries(ideas: list[Idea], known: set[str], detected: datetime, target_s: float,
                       max_age_s: float | None = None, live_price: Callable[[Idea], float | None] | None = None
                       ) -> list[dict]:
    """T-1249: mark each NEW entry event (not in ``known``) of today whose bar closed more than ``target_s`` before
    ``detected`` with ``detail[LATE_DETAIL_KEY]``: still saved and routed, labelled not fresh. An event of an earlier
    IST day is left alone: a live pass stores it as REPLAYED_INTO_LIVE and never routes it (T-365).
    T-1339 alert-quality gate (fails closed): an entry more than ``max_age_s`` after its bar closed, or whose bar or
    detection time cannot be read, also carries ``detail[MISSED_DETAIL_KEY]``; IdeaStore.save_ideas then stores it as
    evidence and shows one information row ("missed ... not an entry", with the live price from ``live_price`` when
    there is one), never an approvable entry. Up to ``target_s`` nothing changes; up to ``max_age_s`` it is LATE only.
    Returns one row per labelled event."""
    out = []
    try:
        day = detected.astimezone(IST).date()
    except (AttributeError, TypeError, ValueError):
        day = None
    for idea in ideas:
        for event in idea.events:
            if event.type not in IDEA_ENTRY_EVENTS or event.event_id in known:
                continue
            try:
                if day is not None and event.at.astimezone(IST).date() != day:
                    continue
                seconds = round((detected - event.at).total_seconds(), 1)
            except (AttributeError, TypeError, ValueError, OverflowError):
                seconds = None   # unreadable bar or detection time: counts as too old
            if seconds is not None and seconds <= target_s:
                continue
            bar_time = event.at.isoformat() if isinstance(event.at, datetime) else str(event.at)
            row = {"seconds": seconds, "target_seconds": target_s, "bar_time": bar_time,
                   "detected_at": detected.isoformat() if isinstance(detected, datetime) else str(detected),
                   "reason": (f"seen {_age_text(seconds)} after its bar closed (target {target_s:.0f} s)"
                              if seconds is not None else "the bar or detection time could not be read")}
            event.detail[LATE_DETAIL_KEY] = row
            missed = max_age_s is not None and (seconds is None or seconds > max_age_s)
            if missed:
                now_price = None
                if live_price is not None:
                    try:
                        now_price = live_price(idea)
                    except Exception as exc:  # noqa: BLE001 - the row then says no live quote; never blocks the gate
                        _log.warning("idea_missed_live_price_failed idea_id=%s error=%s", idea.idea_id,
                                     type(exc).__name__)
                when = clk.ist_hhmm(event.at) if isinstance(event.at, datetime) else "unknown time"
                now_text = f"now Rs {now_price:g} (live quote)" if now_price else "no live quote now"
                event.detail[MISSED_DETAIL_KEY] = {
                    **row, "max_seconds": max_age_s, "now_price": now_price,
                    "message": f"Missed: the setup triggered at {when} at Rs {event.price}; {now_text}; not an entry "
                               f"({row['reason']}; entries older than {max_age_s / 60:.0f} min are not offered)."}
            out.append({"idea_id": idea.idea_id, "symbol": idea.symbol, "kind": idea.kind, "type": event.type,
                        "missed": missed, **row})
    return out

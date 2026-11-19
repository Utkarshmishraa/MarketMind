"""T-4231 (follow-up of the one-stop-in-force change, 19 Nov 2026): the stop in plain words, said the same way by the Ideas card
(ideas.level_check.stop_pair), Ask, the alert rail and the Trades side (the trail detail of a stop alert). The trades service
cannot import ideas code, so the words live here, over the same pair of numbers:

    {"stop_now": 1359.3, "stop_initial": 1167.3, "stop_trailed": True, "stop_moved_at": "<ISO time>" | None,
     "ended_at": "<ISO time>" | None}

"1,359.30 (trailed up from 1,167.30 at 10:42)"; never trailed: "1,167.30"; ended: "final stop 1,759.95 (trailed up from
1,167.30 at 15:40 · ended at 15:40)". Times are IST. Pure: formatting only, no clock."""
from __future__ import annotations

from datetime import datetime, timezone

from shared.contracts.session_date import IST


def hhmm(value) -> str:
    """' at HH:MM' (IST) of an ISO instant (a naive one is read as UTC, 'Z' allowed), '' when absent or unreadable."""
    if not value:
        return ""
    try:
        at = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return ""
    return f" at {(at if at.tzinfo else at.replace(tzinfo=timezone.utc)).astimezone(IST):%H:%M}"


def stop_note(pair: dict) -> str:
    """Where the stop started and when the idea ended, in plain words ("trailed up from 1,167.30 at 10:42", "ended at
    15:40", both joined by a dot), "" for a stop that never trailed and has not ended."""
    now, initial = pair.get("stop_now"), pair.get("stop_initial")
    parts = []
    if pair.get("stop_trailed") and pair.get("stop_reason") == "STOP_TO_COST" and isinstance(initial, (int, float)):
        # T-4255: a stop at the entry price is not "no risk shown": it was moved there from the first stop, on the way up
        parts.append(f"moved to cost (the entry price) from {initial:,.2f}{hhmm(pair.get('stop_moved_at'))}")
    elif pair.get("stop_trailed") and isinstance(now, (int, float)) and isinstance(initial, (int, float)):
        parts.append(f"trailed {'up' if now > initial else 'down'} from {initial:,.2f}{hhmm(pair.get('stop_moved_at'))}")
    if pair.get("ended_at"):
        parts.append(f"ended{hhmm(pair['ended_at'])}")
    return " · ".join(parts)


def stop_words(pair: dict) -> str:
    """The stop in plain words, the same on every surface. "" when there is no stop."""
    now = pair.get("stop_now")
    if not isinstance(now, (int, float)) or now <= 0:
        return ""
    note = stop_note(pair)
    return f"{'final stop ' if pair.get('ended_at') else ''}{now:,.2f}" + (f" ({note})" if note else "")

"""T-4231 (follow-up of the one-stop-in-force change, 19 Nov 2026): the stop in plain words, said the same way by the Ideas card
(ideas.level_check.stop_pair), Ask, the alert rail and the Trades side (the trail detail of a stop alert). The trades service
cannot import ideas code, so the words live here, over the same pair of numbers:

    {"stop_now": 1359.3, "stop_initial": 1167.3, "stop_trailed": True, "stop_moved_at": "<ISO time>" | None,
     "ended_at": "<ISO time>" | None}

"1,359.30 (trailed up from 1,167.30 at 10:42)"; never trailed: "1,167.30"; ended: "final stop 1,759.95 (trailed up from
1,167.30 at 15:40 · ended at 15:40)". Times are IST. Pure: formatting only, no clock.

D-41 (owner, 21 Nov 2026): a trade leg entered on a live idea (open before the fill, its stop still unmoved) has THE IDEA'S
stop as its stop at entry. ``stop_basis`` says where the leg's first stop came from, in one phrase on the Trades side:
"stop from the idea's signal"; when the idea's stop could not be used (on the wrong side of the fill price, or none) the
fill-time stop is kept and the reason is said: "stop from your fill (the idea's stop 120.00 is at or above your entry
115.00: a stop for a long sits below it)". A pair may carry it as ``stop_basis``; the Ideas card says the stop alone."""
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


IDEA_SIGNAL, FILL = "IDEA_SIGNAL", "FILL"   # where a leg's stop at entry came from (D-41)


def stop_basis(kind: str, *, why: str | None = None, signal_stop=None, entry=None, side=None) -> dict:
    """D-41: where a leg's stop at entry came from: IDEA_SIGNAL, or FILL with the plain reason the idea's stop was not
    used (``why`` "no_stop", "wrong_side" with signal_stop, entry and side, or "price_through" with signal_stop)."""
    if kind == IDEA_SIGNAL:
        return {"kind": IDEA_SIGNAL, "reason": None}
    if why == "no_stop":
        reason = "the idea's signal carried no usable stop"
    elif why == "wrong_side" and None not in (signal_stop, entry):
        long = side != "SELL"
        reason = (f"the idea's stop {signal_stop:,.2f} is {'at or above' if long else 'at or below'} your entry "
                  f"{entry:,.2f}: a stop for a {'long' if long else 'short'} sits {'below' if long else 'above'} it")
    elif why == "price_through" and signal_stop is not None:
        reason = f"the price was already through the idea's stop {signal_stop:,.2f}"
    else:
        reason = None
    return {"kind": FILL, "reason": reason}


def basis_words(basis: dict | None) -> str:
    """The stop_basis in plain words, "" when none: "stop from the idea's signal" / "stop from your fill (reason)"."""
    if not isinstance(basis, dict):
        return ""
    if basis.get("kind") == IDEA_SIGNAL:
        return "stop from the idea's signal"
    if basis.get("kind") == FILL:
        return "stop from your fill" + (f" ({basis['reason']})" if basis.get("reason") else "")
    return ""


def stop_note(pair: dict) -> str:
    """Where the stop started and when the idea ended, in plain words ("trailed up from 1,167.30 at 10:42", "ended at
    15:40", both joined by a dot), and (D-41) where a trade leg's stop at entry came from, "" for a stop that never
    trailed, has no basis and has not ended."""
    now, initial = pair.get("stop_now"), pair.get("stop_initial")
    parts = []
    if pair.get("stop_trailed") and pair.get("stop_reason") == "STOP_TO_COST" and isinstance(initial, (int, float)):
        # T-4255: a stop at the entry price is not "no risk shown": it was moved there from the first stop, on the way up
        parts.append(f"moved to cost (the entry price) from {initial:,.2f}{hhmm(pair.get('stop_moved_at'))}")
    elif pair.get("stop_trailed") and isinstance(now, (int, float)) and isinstance(initial, (int, float)):
        parts.append(f"trailed {'up' if now > initial else 'down'} from {initial:,.2f}{hhmm(pair.get('stop_moved_at'))}")
    if basis_words(pair.get("stop_basis")):
        parts.append(basis_words(pair["stop_basis"]))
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

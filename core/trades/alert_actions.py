"""T-3972 slice (the 17 Nov channel study: each lifecycle message there is one action line): the NEXT ACTION of an alert on your own
trade, in a few plain words, read from the plan the card already holds (the one verdict, personal_rules._verdict: HOLD / BOOK /
EXIT from the stop, its trail and the targets). No new trading rule and no new level: every figure is the verdict's own stop,
advised stop or target. Advice words only, never an order (D-006); segment generic (a bought or sold option, future, share).

``action_line(event_type, verdict)`` -> one line of at most ``MAX_WORDS`` words, or None when the verdict says nothing to do
(the alert then keeps its own words). Pure.

Built: target reached (book part / move the stop), stop hit or trailing stop hit, the plan's exit time, every target reached.
Left for the next slices of the ticket: the ideas side steps (ready, entered, cancelled before entry), the spoken alert, and the
"stop to target 1 after target 2" step, which is the ideas ladder rule and is not in the Trades verdict."""
from __future__ import annotations

from typing import Any

from shared.contracts.event_kinds import STOP_HIT_KINDS, target_number
from shared.contracts.numeric import parse_number

MAX_WORDS = 12


def _price(value: Any) -> str:
    number = parse_number(value)
    return "" if number is None else f"{number:,.2f}"


def action_line(event_type: str | None, verdict: dict | None) -> str | None:
    kind = str(event_type or "").upper()
    v = verdict if isinstance(verdict, dict) else {}
    reason, action = v.get("reason"), v.get("action")
    if target_number(kind) is not None:
        if reason in ("ALL_TARGETS",):
            return "Every target is reached: exit the rest."
        stop = _price(v.get("advised_stop"))
        where = f"to {stop}" if stop else "as the plan says"
        head = "Book part. " if action == "BOOK" else ""
        if reason in ("TARGET_REACHED", "TARGET_REACHED_SINGLE_LOT") and stop:
            return f"{head}Move the stop {where}."
        if reason in ("TARGET_REACHED", "TARGET_REACHED_SINGLE_LOT"):
            return f"{head}Keep the stop where it is.".strip()
        return None
    if kind in STOP_HIT_KINDS or kind == "MIA_STOP_REACHED":
        if reason in ("STOP", "STOP_HIT_RECORDED") and action == "EXIT":
            level = _price(v.get("stop"))
            return f"Exit: the stop{f' {level}' if level else ''} is hit." if reason == "STOP" else \
                f"Stop{f' {level}' if level else ''} was touched; the price is back. Your call."
        if reason == "STOP_DOUBT":
            return "The price through the stop is not believed yet: read again."
        return None
    if kind == "PLAN_EXIT_REACHED":
        return "Your plan's exit time is here: close it as planned."
    return None

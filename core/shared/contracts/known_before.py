"""Review C / workstream A7 (17 Nov 2026): every feature uses only information available at the decision time.

``leaks(node, decision_at)`` walks a feature body (dicts and lists, any depth) and returns every value dated AFTER the
decision: an ISO date-time string or datetime with a time zone later than ``decision_at``, or an ISO date (or date)
later than its IST day. ``skip`` names keys whose values are plans or contract terms, not observations (an expiry, a
planned exit time), and are never read as features. ``assert_known_before`` raises ``LookAhead`` naming each leak. Pure,
no I/O; the lane replay audit (backtest.sandbox.lane_pass rows) and the second opinion's facts bodies
(ideas.alerts.second_opinion) use it.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any, Iterable

IST = timezone(timedelta(hours=5, minutes=30))


class LookAhead(ValueError):
    """A feature is dated after the decision it fed."""


def _when(value: Any) -> datetime | date | None:
    if isinstance(value, datetime):
        return value if value.tzinfo is not None else None
    if isinstance(value, date):
        return value
    if not isinstance(value, str) or len(value) < 10 or value[4:5] != "-" or value[7:8] != "-":
        return None
    try:
        if len(value) == 10:
            return date.fromisoformat(value)
        at = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return at if at.tzinfo is not None else None


def leaks(node: Any, decision_at: datetime, skip: Iterable[str] = (), path: str = "") -> list[str]:
    """``path: value`` of every value in ``node`` dated after ``decision_at`` (aware). [] when none."""
    skip = set(skip)
    out: list[str] = []
    if isinstance(node, dict):
        for k, v in node.items():
            if str(k) not in skip:
                out += leaks(v, decision_at, skip, f"{path}{k}.")
    elif isinstance(node, (list, tuple)):
        for i, v in enumerate(node):
            out += leaks(v, decision_at, skip, f"{path}{i}.")
    else:
        w = _when(node)
        if isinstance(w, datetime) and w > decision_at:
            out.append(f"{path.rstrip('.')}: {node}")
        elif w is not None and not isinstance(w, datetime) and w > decision_at.astimezone(IST).date():
            out.append(f"{path.rstrip('.')}: {node}")
    return out


def assert_known_before(node: Any, decision_at: datetime, skip: Iterable[str] = ()) -> None:
    found = leaks(node, decision_at, skip)
    if found:
        raise LookAhead(f"{len(found)} value(s) dated after the decision at {decision_at.isoformat()}: "
                        + "; ".join(found[:10]))

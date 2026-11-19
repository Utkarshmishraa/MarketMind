"""T-911: the one alert model. Pure: no SQLite, no clock except the ``now`` argument.

* A producer reports a ``Fact`` (kind, subject, severity, the time of its data). It never decides tier, cooldown, sound
  or acknowledgement.
* ``alert_id(kind, subject, session)`` = sha256("kind|subject|session")[:24]. The same fact from two producers, or the
  same fact again, is the same alert: it is updated, never duplicated. ``alert_key`` adds ``#<fire_no>`` once an alert
  fired again after it ended, so a device can tell a new firing from the old one (acks follow the current firing).
* ``decide(existing, fact, now, cfg)`` is the only rule set: fire, refresh, escalate, suppress (cooldown), resolve.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from ideas.alerts.config import SESSION_END, cooldown_for

from ideas.clock import IST
RANK = {"info": 1, "action": 2, "critical": 3}
OPEN_STATES = ("FIRING", "ACKED")
DISMISSED = "DISMISSED"   # T-2037: shown state (stored RESOLVED + resolve_reason DISMISSED: no schema change)
STATES = ("FIRING", "ACKED", "RESOLVED", "EXPIRED", DISMISSED)

# decisions
FIRE, REFIRE, ESCALATE, REFRESH, SUPPRESS, RESOLVE, NOOP, DUPLICATE, NOT_ALERT = (
    "FIRED", "REFIRED", "ESCALATED", "REFRESHED", "SUPPRESSED", "RESOLVED", "NOOP", "DUPLICATE", "NOT_ALERT")
NOTIFYING = (FIRE, REFIRE, ESCALATE)


@dataclass(frozen=True)
class Fact:
    """What a producer saw. ``status`` "cleared" = the condition no longer holds (auto-resolve)."""
    kind: str
    subject: str
    severity: str
    producer: str
    producer_ref: str
    at: datetime
    data_as_of: datetime | None = None
    data_source: str | None = None
    status: str = "active"
    entry: bool = False
    symbol: str | None = None
    title: str | None = None
    category: str | None = None
    position_id: str | None = None
    idea_id: str | None = None
    tradingsymbol: str | None = None
    detail: dict = field(default_factory=dict)
    test: bool = False

    @property
    def session(self) -> str:
        return self.at.astimezone(IST).date().isoformat()

    @property
    def alert_id(self) -> str:
        return alert_id(self.kind, self.subject, self.session)


# Review 23 Oct (double stop siren): kinds that name ONE fact for identity (dedupe / merge). The idea's STOP_HIT and the
# Tracker's TRAILING_STOP_HIT for one linked trade are the same stop: one alert, hashed under the family's base kind
# (STOP_HIT, so the ids of plain stop alerts do not change). The alert shows the more specific kind (``shown_kind``).
IDENTITY_KIND = {"TRAILING_STOP_HIT": "STOP_HIT"}


def identity_kind(kind: str) -> str:
    k = str(kind or "").upper()
    return IDENTITY_KIND.get(k, k)


def shown_kind(stored: str | None, incoming: str) -> str:
    """The kind an alert shows when ``incoming`` merges into an alert stored as ``stored``: the more specific member of
    the family (TRAILING_STOP_HIT names where the stop came from); otherwise the stored kind stays."""
    inc = str(incoming or "").upper()
    if not stored:
        return inc
    old = str(stored).upper()
    if old != inc and identity_kind(old) == identity_kind(inc) and inc in IDENTITY_KIND:
        return inc
    return old


def alert_id(kind: str, subject: str, session: str) -> str:
    return hashlib.sha256(f"{identity_kind(kind)}|{subject}|{session}".encode("utf-8")).hexdigest()[:24]


def legacy_alert_ids(kind: str, subject: str, session: str) -> list[str]:
    """Code review 23 Oct #9: the ids the family members of ``kind`` had BEFORE IDENTITY_KIND (each hashed under its own
    kind). A TRAILING_STOP_HIT stored by the old build in this session is found under its old id, so a deploy inside
    a session never fires the same stop a second time while the old row stays FIRING."""
    base = identity_kind(kind)
    return [hashlib.sha256(f"{member}|{subject}|{session}".encode("utf-8")).hexdigest()[:24]
            for member, family in IDENTITY_KIND.items() if family == base]


def alert_key(alert_id_: str, fire_no: int) -> str:
    return alert_id_ if int(fire_no or 1) <= 1 else f"{alert_id_}#{int(fire_no)}"


def split_key(key: str) -> str:
    """``<alert_id>#<n>`` -> ``<alert_id>``; any other key unchanged."""
    text = str(key or "")
    head, sep, tail = text.rpartition("#")
    return head if sep and tail.isdigit() and len(head) == 24 else text


def parse_time(value) -> datetime | None:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if not value:
        return None
    try:
        at = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return at if at.tzinfo else at.replace(tzinfo=timezone.utc)


def effective_state(row: dict, now: datetime) -> str:
    """The stored state, with an open alert past its expiry read as EXPIRED (the sweep writes it later). T-2037: an
    alert the user dismissed is stored RESOLVED with resolve_reason DISMISSED and reads as DISMISSED (terminal)."""
    state = row["state"]
    expires = parse_time(row.get("expires_at"))
    if state in OPEN_STATES and expires is not None and expires <= now:
        return "EXPIRED"
    if state == "RESOLVED" and row.get("resolve_reason") == DISMISSED:
        return DISMISSED
    return state


def ended_at(row: dict, now: datetime) -> datetime:
    if row["state"] == "RESOLVED" and row.get("resolved_at"):
        return parse_time(row["resolved_at"]) or now
    return min(parse_time(row.get("expires_at")) or now, now)


def decide(existing: dict | None, fact: Fact, now: datetime, cfg: dict) -> tuple[str, str]:
    """(decision, reason). ``existing`` is the stored alert row of ``fact.alert_id`` (None when there is none)."""
    state = effective_state(existing, now) if existing else None
    is_open = state in OPEN_STATES
    if fact.status == "cleared":
        return (RESOLVE, "CONDITION_CLEARED") if is_open else (NOOP, "not open")
    if existing is None:
        return FIRE, "new"
    rank_up = RANK.get(fact.severity, 1) > RANK.get(existing.get("severity"), 1)
    if is_open:
        return (ESCALATE, f"severity {existing.get('severity')} -> {fact.severity}") if rank_up else (REFRESH, "repeat")
    if rank_up:
        return ESCALATE, f"severity {existing.get('severity')} -> {fact.severity} (cooldown ignored)"
    if state == DISMISSED:   # T-2037 quiet until new: a different kind, subject or session is a different alert
        return SUPPRESS, "dismissed: quiet until a new event"
    if fact.severity == "critical":
        return REFIRE, "critical is never suppressed"
    until = ended_at(existing, now) + timedelta(seconds=cooldown_for(fact.kind, cfg))
    if now < until:
        return SUPPRESS, f"cooldown until {cooldown_end_words(until, now)}"
    return REFIRE, "cooldown passed"


def cooldown_end_words(until: datetime, now: datetime) -> str:
    """T-3872 (Logs sweep 17 Nov 2026: the Logs line read 'cooldown until 2026-11-17T06:50:11.123456+00:00'): when a
    cooldown ends, as the owner reads a clock: 'HH:MM IST', with the day only when it is not ``now``'s IST day."""
    end = until.astimezone(IST)
    day = "" if end.date() == now.astimezone(IST).date() else f" on {end.day} {end:%b}"
    return f"{end:%H:%M} IST{day}"


def expires_at(kind: str, severity: str, fired: datetime, cfg: dict, session_close=None) -> datetime:
    """Fire time + the kind's TTL; ``session_end`` = the IST session close of the fire day (``session_close(day)`` gives
    it; at least 30 minutes after the fire time, so an alert raised after the close is still seen)."""
    from ideas.alerts.config import ttl_for
    ttl = ttl_for(kind, severity, cfg)
    if ttl == SESSION_END:
        close = session_close(fired.astimezone(IST).date()) if session_close else None
        floor = fired + timedelta(minutes=30)
        return max(close, floor) if close is not None else fired + timedelta(hours=8)
    return fired + timedelta(seconds=float(ttl))


def data_age(fired: datetime, as_of: datetime | None) -> float | None:
    return None if as_of is None else round(max(0.0, (fired - as_of).total_seconds()), 1)

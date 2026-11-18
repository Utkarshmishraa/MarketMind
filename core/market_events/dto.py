"""The shapes market_events reads and writes, and the rules that belong to a shape (T-4131: the DTO layer).

One event (``Event``) is one dated, sourced fact: a results day, a board meeting, an F&O ban, an expiry, a macro
release. A source file (``SourceFile``) is what the repository keeps per source. A download answers one
``SourceResult`` per source. Nothing here reads a file, the network or the clock; the rules here only convert and
identify values, so every layer (controller, service, repository, adapters) shares one definition.
"""
from __future__ import annotations

from datetime import date, datetime, time
from typing import Any, TypedDict

from shared.session import IST   # T-2838: the one IST constant

REQUIRED_FIELDS = ("event_type", "symbol", "date", "title", "source_url", "known_at", "fetched_at")
RELEASE_TYPES = ("MACRO_RELEASE", "RELEASE_PUBLISHED")   # T-3611: market_events.releases
# T-3552: events whose date can move. A re-download that lists the same event (same type, symbol and title) on another
# date REVISES the stored upcoming one (version + 1, the old date kept in ``revisions``, shared.contracts.forward_events)
# instead of keeping both; an event dated before the download day is history and never revised.
REVISED_TYPES = ("CORP_ACTION", "RESULTS")


class Event(TypedDict, total=False):
    """One stored event. ``symbol`` is None for a market-wide event; ``known_at`` is when it was first public or seen
    (an as-of query never shows it earlier); ``details`` is a small source-specific dict."""
    event_type: str
    symbol: str | None
    date: str
    time: str | None
    title: str
    source_url: str
    known_at: str
    fetched_at: str
    last_seen_at: str
    source: str
    sources: list[str]
    details: dict[str, Any]
    version: int
    revisions: list[dict[str, Any]]


class SourceFile(TypedDict, total=False):
    """The repository's file of one source: its last attempt, its last good download and the merged events. A failed
    download changes only status and error; the last good events stay."""
    source: str
    status: str            # OK | UNAVAILABLE
    source_url: str
    last_attempt_at: str
    last_success_at: str | None
    error: str | None
    meta: dict[str, Any]
    fetched_count: int
    events: list[Event]


class SourceStatus(TypedDict):
    """One row of ``market_events.cli status``: a source file's state without its events."""
    source: str
    status: str
    last_attempt_at: str | None
    last_success_at: str | None
    error: str | None
    events: int
    meta: dict[str, Any]


class SourceResult(TypedDict, total=False):
    """What one source's download answered: OK with counts and its meta (the ban list adds trade_date, symbols and
    the push outcome), or UNAVAILABLE with the reason and the age of the copy that stays in use."""
    status: str
    fetched: int
    stored: int | None
    error: str
    reason: str
    last_success_at: str | None
    age_days: int | None
    push_error: str
    push_attempts: int
    pushed: bool
    trade_date: str
    symbols: list[str]
    fetched_at: str
    constituents: int
    fetched_on: str
    changed_symbols: list[str]


def to_date(value: date | str) -> date:
    """A calendar day from a date, an aware or naive datetime (aware ones are read in IST) or an ISO string."""
    if isinstance(value, datetime):
        return value.astimezone(IST).date() if value.tzinfo else value.date()
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value)[:10])


def to_datetime(value: datetime | date | str) -> datetime:
    """Aware datetime; naive values and bare dates are read as IST (end of a bare date is NOT implied)."""
    if isinstance(value, str):
        value = datetime.fromisoformat(value) if ("T" in value or " " in value) else date.fromisoformat(value)
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=IST)
    return datetime.combine(value, time.min, IST)


def event_key(event: Event) -> tuple:
    """The identity two downloads of the same event share: (type, symbol, date), with the subject for corporate
    actions and the release name for macro releases."""
    # T-3552: one stock can have several corporate actions on one ex-date (a dividend and a bonus), so the subject is
    # part of their key
    if event["event_type"] == "CORP_ACTION":
        return event["event_type"], event.get("symbol") or "", event["date"], event.get("title") or ""
    if event["event_type"] in RELEASE_TYPES:   # T-3611: two releases (US CPI and NFP) can share a day
        return event["event_type"], (event.get("details") or {}).get("release") or "", event["date"]
    return event["event_type"], event.get("symbol") or "", event["date"]


def event_identity(event: Event) -> tuple | None:
    """The date-free identity of an event whose date can move (REVISED_TYPES), else None."""
    if event.get("event_type") not in REVISED_TYPES:
        return None
    return event["event_type"], event.get("symbol") or "", str(event.get("title") or "").strip().lower()


def validate(event: Event) -> Event:
    """The event with its date and times in the stored ISO form; ValueError naming the missing fields."""
    missing = [f for f in REQUIRED_FIELDS if f not in event]
    if missing:
        raise ValueError(f"event missing {missing}")
    event["date"] = to_date(event["date"]).isoformat()
    event["known_at"] = to_datetime(event["known_at"]).isoformat()
    event["fetched_at"] = to_datetime(event["fetched_at"]).isoformat()
    return event


def sort_key(event: Event) -> tuple:
    """The one order of an event list: date, time, type, symbol."""
    return event["date"], event.get("time") or "", event["event_type"], event.get("symbol") or ""

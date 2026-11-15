"""JSON event store with as-of queries.

One file per source under the configured data dir::

    {"source": "nse_fo_ban", "status": "OK" | "UNAVAILABLE", "source_url": ..., "last_attempt_at": ...,
     "last_success_at": ..., "error": null, "meta": {...}, "events": [event, ...]}

Event schema: {event_type, symbol, date, time?, title, source_url, known_at, fetched_at} plus
`source`, `last_seen_at` and an optional small `details` dict. `symbol` is null for market-wide events.

A failed download never erases the last good events: the file keeps them and only status/error change.
Re-downloads merge by (event_type, symbol, date) and keep the EARLIEST known_at, so an as-of query never
sees an event before it was first public/seen.
"""
from __future__ import annotations

import json
import os
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import Iterable
from zoneinfo import ZoneInfo

import yaml

from shared.data_dirs import IDEAS_DATA_DIR   # T-2519: the one list of the data folders

IST = ZoneInfo("Asia/Kolkata")
MIA_ROOT = Path(__file__).resolve().parents[1]
CONFIG_PATH = MIA_ROOT / "config" / "market_events.yaml"
REQUIRED_FIELDS = ("event_type", "symbol", "date", "title", "source_url", "known_at", "fetched_at")


def load_config(path: Path | str | None = None) -> dict:
    with open(path or os.getenv("MARKET_EVENTS_CONFIG") or CONFIG_PATH, encoding="utf-8") as handle:
        return yaml.safe_load(handle) or {}


def resolve(path: str | Path) -> Path:
    path = Path(path)
    return path if path.is_absolute() else MIA_ROOT / path


def data_dir(config: dict | None = None) -> Path:
    override = os.getenv("MARKET_EVENTS_DIR")
    if override:
        return Path(override)
    config = config if config is not None else load_config()
    return resolve(config.get("data_dir") or IDEAS_DATA_DIR / "market_events")


def cache_dir(config: dict | None = None) -> Path:
    """The raw HTTP response cache: ``<MARKET_EVENTS_DIR>/cache`` when the store is moved by the environment (T-1640:
    the jobs-owned volume; the cache then moves with it), otherwise the configured ``cache_dir``."""
    override = os.getenv("MARKET_EVENTS_DIR")
    if override:
        return Path(override) / "cache"
    config = config if config is not None else load_config()
    return resolve(config.get("cache_dir") or IDEAS_DATA_DIR / "market_events" / "cache")


def to_date(value: date | str) -> date:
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


RELEASE_TYPES = ("MACRO_RELEASE", "RELEASE_PUBLISHED")   # T-3611: market_events.releases


def _key(event: dict) -> tuple:
    # T-3552: one stock can have several corporate actions on one ex-date (a dividend and a bonus), so the subject is
    # part of their key
    if event["event_type"] == "CORP_ACTION":
        return event["event_type"], event.get("symbol") or "", event["date"], event.get("title") or ""
    if event["event_type"] in RELEASE_TYPES:   # T-3611: two releases (US CPI and NFP) can share a day
        return event["event_type"], (event.get("details") or {}).get("release") or "", event["date"]
    return event["event_type"], event.get("symbol") or "", event["date"]


# T-3552: events whose date can move. A re-download that lists the same event (same type, symbol and title) on another
# date REVISES the stored upcoming one (version + 1, the old date kept in ``revisions``, shared.contracts.forward_events)
# instead of keeping both; an event dated before the download day is history and never revised.
REVISED_TYPES = ("CORP_ACTION", "RESULTS")


def _identity(event: dict) -> tuple | None:
    if event.get("event_type") not in REVISED_TYPES:
        return None
    return event["event_type"], event.get("symbol") or "", str(event.get("title") or "").strip().lower()


def _apply_revisions(merged: dict[tuple, dict], new: list[dict], today: date) -> None:
    from shared.contracts.forward_events import revise
    upcoming: dict[tuple, tuple] = {}
    for key, old in merged.items():
        ident = _identity(old)
        if ident is not None and to_date(old["date"]) >= today:
            upcoming.setdefault(ident, key)
    for event in new:
        ident = _identity(event)
        old_key = upcoming.get(ident) if ident is not None else None
        if old_key is None or old_key == _key(event) or old_key not in merged:
            continue
        old = merged.pop(old_key)
        event.update({k: v for k, v in revise(old, event).items() if k in ("version", "revisions")})


def validate(event: dict) -> dict:
    missing = [f for f in REQUIRED_FIELDS if f not in event]
    if missing:
        raise ValueError(f"event missing {missing}")
    event["date"] = to_date(event["date"]).isoformat()
    event["known_at"] = to_datetime(event["known_at"]).isoformat()
    event["fetched_at"] = to_datetime(event["fetched_at"]).isoformat()
    return event


def merge_events(old: Iterable[dict], new: Iterable[dict], prune_before: date | None = None,
                 today: date | None = None) -> list[dict]:
    """``today`` (the download day, IST): upcoming events of REVISED_TYPES that moved are revised, not doubled."""
    merged: dict[tuple, dict] = {_key(e): dict(e) for e in old}
    new = [validate(dict(e)) for e in new]
    if today is not None:
        _apply_revisions(merged, new, today)
    for event in new:
        event.setdefault("last_seen_at", event["fetched_at"])
        previous = merged.get(_key(event))
        if previous:
            earliest = min(previous["known_at"], event["known_at"], key=lambda v: to_datetime(v))
            first_fetch = min(previous["fetched_at"], event["fetched_at"], key=lambda v: to_datetime(v))
            event = {**previous, **event, "known_at": earliest, "fetched_at": first_fetch,
                     "last_seen_at": event["fetched_at"]}
        merged[_key(event)] = event
    rows = [e for e in merged.values() if prune_before is None or to_date(e["date"]) >= prune_before]
    return sorted(rows, key=lambda e: (e["date"], e.get("time") or "", e["event_type"], e.get("symbol") or ""))


class EventStore:
    def __init__(self, directory: Path | str):
        self.directory = Path(directory)

    def path(self, source: str) -> Path:
        return self.directory / f"{source}.json"

    def read(self, source: str) -> dict | None:
        try:
            return json.loads(self.path(source).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    def _write(self, source: str, payload: dict) -> None:
        self.directory.mkdir(parents=True, exist_ok=True)
        tmp = self.path(source).with_suffix(".json.tmp")
        tmp.write_text(json.dumps(payload, indent=1, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self.path(source))

    def record_success(self, source: str, events: list[dict], *, attempted_at: datetime, source_url: str,
                       retention_days: int | None = None, meta: dict | None = None) -> dict:
        previous = self.read(source) or {}
        prune = (attempted_at.astimezone(IST).date() - timedelta(days=retention_days)) if retention_days else None
        merged = merge_events(previous.get("events") or [], events, prune, today=attempted_at.astimezone(IST).date())
        payload = {"source": source, "status": "OK", "source_url": source_url,
                   "last_attempt_at": attempted_at.isoformat(), "last_success_at": attempted_at.isoformat(),
                   "error": None, "meta": meta or {}, "fetched_count": len(events), "events": merged}
        self._write(source, payload)
        return payload

    def record_failure(self, source: str, error: str, *, attempted_at: datetime, source_url: str) -> dict:
        previous = self.read(source) or {"source": source, "events": [], "last_success_at": None, "meta": {}}
        payload = {**previous, "source": source, "status": "UNAVAILABLE", "source_url": source_url,
                   "last_attempt_at": attempted_at.isoformat(), "error": str(error)[:300]}
        self._write(source, payload)
        return payload

    def sources(self) -> list[str]:
        if not self.directory.is_dir():
            return []
        return sorted(p.stem for p in self.directory.glob("*.json"))

    def status(self) -> list[dict]:
        rows = []
        for source in self.sources():
            payload = self.read(source) or {}
            rows.append({"source": source, "status": payload.get("status", "UNKNOWN"),
                         "last_attempt_at": payload.get("last_attempt_at"),
                         "last_success_at": payload.get("last_success_at"), "error": payload.get("error"),
                         "events": len(payload.get("events") or []), "meta": payload.get("meta") or {}})
        return rows


def events_between(start: date | str, end: date | str, symbols: Iterable[str] | None = None,
                   as_of: datetime | date | str | None = None, *, event_types: Iterable[str] | None = None,
                   include_market_wide: bool = True, dedupe: bool = True,
                   directory: Path | str | None = None) -> list[dict]:
    """Events dated in [start, end] (inclusive) that were known at `as_of` (default: everything stored).

    - `symbols`: keep only these symbols (case-insensitive); market-wide events (symbol null) are kept
      unless `include_market_wide=False`.
    - `as_of`: aware datetime / ISO string / date (a bare date means 00:00 IST that day). Events whose
      `known_at` is later are hidden, which is what back-tests need to avoid look-ahead.
    - `dedupe`: the same (event_type, symbol, date) from several sources is returned once, with the
      earliest `known_at` and a `sources` list.
    """
    first, last = to_date(start), to_date(end)
    wanted = {s.upper().strip() for s in symbols} if symbols is not None else None
    types = set(event_types) if event_types else None
    cutoff = to_datetime(as_of) if as_of is not None else None
    store = EventStore(directory or data_dir())
    found: dict[tuple, dict] = {}
    rows: list[dict] = []
    for source in store.sources():
        for event in (store.read(source) or {}).get("events") or []:
            day = to_date(event["date"])
            if not first <= day <= last or (types and event["event_type"] not in types):
                continue
            symbol = event.get("symbol")
            if wanted is not None and (symbol is None and not include_market_wide
                                       or symbol is not None and symbol.upper() not in wanted):
                continue
            if cutoff is not None and to_datetime(event["known_at"]) > cutoff:
                continue
            event = {**event, "source": event.get("source") or source}
            if not dedupe:
                rows.append(event)
                continue
            current = found.get(_key(event))
            if current is None:
                found[_key(event)] = {**event, "sources": [event["source"]]}
            else:
                current["sources"].append(event["source"])
                if to_datetime(event["known_at"]) < to_datetime(current["known_at"]):
                    found[_key(event)] = {**event, "sources": current["sources"]}
    rows = rows if not dedupe else list(found.values())
    return sorted(rows, key=lambda e: (e["date"], e.get("time") or "", e["event_type"], e.get("symbol") or ""))

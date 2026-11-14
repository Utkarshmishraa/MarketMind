"""T-3611: scheduled macro releases (scheduled vs actual release time) in the one market event store.

Sources (config/market_events.yaml `sources`, each read at most once per download, polite http):
  bls_schedule     BLS "Economic News Release" calendar (ICS): US CPI and the Employment Situation (NFP)
  bea_schedule     BEA release calendar (ICS): US GDP estimates
  eia_wpsr         EIA Weekly Petroleum Status Report: reviewed rule (Wednesday 10:30 ET) and its published
                   holiday exceptions (reviewed data, like rbi_mpc: the page is HTML, not a feed)
  release_actuals  the ACTUAL release time: the issuer's own announcement as the AI news collector first saw it
                   (GET {AIAD_URL}/v1/news/releases, aiad.news.releases); the AI service off = UNAVAILABLE, last good kept
RBI MPC (rbi_mpc), FOMC and MoSPI CPI / GDP (config/event_calendar.yaml) stay where they are; a calendar entry with a
`release` id is paired with its actual time the same way (card_suffix).

Events: MACRO_RELEASE {date: IST day of the scheduled instant, time: IST HH:MM, details: release, scheduled_at (UTC
ISO), scheduled_local, agency, region} and RELEASE_PUBLISHED {details: release, actual_at, first_seen_at, by}. Nothing
is inferred: a release whose announcement was not seen has no actual time (said, never filled in).
"""
from __future__ import annotations

import os
import re
from datetime import UTC, date, datetime, timedelta
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

import httpx

from market_events.store import IST
_TZ = {"US-Eastern": "America/New_York", "America/New_York": "America/New_York"}
RELEASE_SOURCES = ("bls_schedule", "bea_schedule", "eia_wpsr", "release_actuals")
TOKEN_FILE_ENV = "SCHEDULER_AIAD_TOKEN_FILE"


class ReleaseSourceError(Exception):
    """A release source could not be read; the store keeps its last good events."""


def _unfold(text: str) -> list[str]:
    return re.sub(r"\r?\n[ \t]", "", text).splitlines()


def _ics_instant(name: str, value: str) -> datetime | None:
    """DTSTART;TZID=US-Eastern:20261110T083000 / DTSTART;VALUE=DATE-TIME:20261125T133000Z -> aware UTC."""
    try:
        if value.endswith("Z"):
            return datetime.strptime(value, "%Y%m%dT%H%M%SZ").replace(tzinfo=UTC)
        moment = datetime.strptime(value, "%Y%m%dT%H%M%S")
    except ValueError:
        return None
    zone = re.search(r"TZID=([^;:]+)", name)
    if not zone or zone.group(1) not in _TZ:
        return None   # an unknown zone is not guessed
    return moment.replace(tzinfo=ZoneInfo(_TZ[zone.group(1)])).astimezone(UTC)


def _event(release: str, label: str, at: datetime, *, source: str, url: str, known_at: datetime, fetched_at: datetime,
           agency: str, region: str, local_zone: str) -> dict:
    ist = at.astimezone(IST)
    local = at.astimezone(ZoneInfo(local_zone))
    return {"event_type": "MACRO_RELEASE", "symbol": None, "date": ist.date().isoformat(), "time": ist.strftime("%H:%M"),
            "title": label, "source_url": url, "known_at": known_at.isoformat(), "fetched_at": fetched_at.isoformat(),
            "source": source, "details": {"release": release, "scheduled_at": at.isoformat(), "agency": agency,
                                          "region": region, "scheduled_local": local.strftime("%Y-%m-%d %H:%M %Z")}}


def parse_ics(text: str, cfg: dict, *, source: str, fetched_at: datetime) -> list[dict]:
    """The kept releases (cfg.keep: [{prefix, release, label}]) from an agency ICS calendar, from 7 days back to
    cfg.horizon_days ahead. known_at = the calendar's DTSTAMP (when the entry was published) or the fetch time."""
    if "BEGIN:VCALENDAR" not in text:
        raise ReleaseSourceError("not an ICS calendar (likely blocked)")
    keep = cfg.get("keep") or []
    first, last = fetched_at - timedelta(days=7), fetched_at + timedelta(days=int(cfg.get("horizon_days") or 120))
    out = []
    for block in text.split("BEGIN:VEVENT")[1:]:
        fields: dict[str, tuple[str, str]] = {}
        for line in _unfold(block):
            head, _, value = line.partition(":")
            fields.setdefault(head.split(";")[0], (head, value.strip()))
        summary = fields.get("SUMMARY", ("", ""))[1].replace("\\,", ",")
        rule = next((k for k in keep if summary.startswith(k["prefix"])), None)
        at = _ics_instant(*fields["DTSTART"]) if rule and "DTSTART" in fields else None
        if rule is None or at is None or not first <= at <= last:
            continue
        raw_stamp = fields.get("DTSTAMP", ("", ""))[1]
        try:
            stamp = datetime.strptime(raw_stamp, "%Y%m%dT%H%M%SZ").replace(tzinfo=UTC) if raw_stamp else None
        except ValueError:
            stamp = None
        out.append(_event(rule["release"], f"{rule['label']} ({summary})", at, source=source,
                          url=cfg.get("page_url") or cfg["url"], known_at=min(stamp or fetched_at, fetched_at),
                          fetched_at=fetched_at, agency=cfg.get("agency", ""), region=cfg.get("region", "US"),
                          local_zone="America/New_York"))
    if not out:
        raise ReleaseSourceError("the calendar holds none of the kept releases in the window")
    return out


def wpsr_events(cfg: dict, *, fetched_at: datetime) -> list[dict]:
    """EIA WPSR: every Wednesday at cfg.time ET for cfg.weeks_ahead weeks, a holiday week moved to its published
    alternate (cfg.exceptions: [week_ending, release_date, time]). known_at = the day the schedule page was reviewed."""
    zone = ZoneInfo("America/New_York")
    reviewed = datetime.combine(date.fromisoformat(str(cfg["reviewed_on"])), datetime.min.time(), IST)
    moved = {date.fromisoformat(str(w)): (date.fromisoformat(str(d)), str(t)) for w, d, t in cfg.get("exceptions") or []}
    hh, mm = (int(x) for x in str(cfg["time"]).split(":"))   # the issuer's own ET release time (config)
    today = fetched_at.astimezone(zone).date()
    wednesday = today - timedelta(days=(today.weekday() - 2) % 7)
    out = []
    for week in range(int(cfg.get("weeks_ahead") or 8) + 1):
        standard = wednesday + timedelta(weeks=week)
        day, at_time = moved.get(standard - timedelta(days=5), (standard, f"{hh:02d}:{mm:02d}"))
        h, m = (int(x) for x in at_time.split(":"))
        at = datetime(day.year, day.month, day.day, h, m, tzinfo=zone).astimezone(UTC)
        out.append(_event("US_EIA_WPSR", "US EIA Weekly Petroleum Status Report", at, source="eia_wpsr",
                          url=cfg["source_url"], known_at=min(reviewed, fetched_at), fetched_at=fetched_at,
                          agency="EIA", region="US", local_zone="America/New_York"))
    return out


def actual_events(payload: dict, *, fetched_at: datetime, source_url: str) -> list[dict]:
    """RELEASE_PUBLISHED rows from the AI news releases read. actual_at = the issuer's own publish time when the
    feed gave one, else the collector's first sight; known_at = the first sight (never earlier)."""
    if not isinstance(payload, dict) or payload.get("status") != "OK":
        raise ReleaseSourceError(str((payload or {}).get("reason") or "the AI news releases read was not OK"))
    out = []
    for item in payload.get("items") or []:
        try:
            seen = datetime.fromisoformat(str(item["first_seen_at"]))
            actual = datetime.fromisoformat(str(item.get("published_at") or item["first_seen_at"]))
        except (KeyError, ValueError):
            continue
        ist = actual.astimezone(IST)
        out.append({"event_type": "RELEASE_PUBLISHED", "symbol": None, "date": ist.date().isoformat(),
                    "time": ist.strftime("%H:%M"), "title": str(item.get("title") or "")[:200],
                    "source_url": str(item.get("link") or source_url), "known_at": seen.isoformat(),
                    "fetched_at": fetched_at.isoformat(), "source": "release_actuals",
                    "details": {"release": str(item.get("release") or ""), "actual_at": actual.isoformat(),
                                "first_seen_at": seen.isoformat(), "by": str(item.get("source_id") or "")}})
    return out


def fetch_actuals(cfg: dict, *, now: datetime, transport: httpx.BaseTransport | None = None) -> tuple[dict, str]:
    """One read of the AI service's release sightings since cfg.lookback_days. (payload, url)."""
    from shared.contracts.aiad_client import client_token

    url = str(cfg.get("source_url") or "http://127.0.0.1:8766/v1/news/releases")
    base = os.getenv("AIAD_URL", "").strip().rstrip("/")
    if base:   # inside the stack the AI service is reached by its service name (AIAD_URL), as every AI client does
        url = base + urlsplit(url).path
    token = client_token(TOKEN_FILE_ENV)
    if not token:
        raise ReleaseSourceError("no AI client token")
    since = (now - timedelta(days=int(cfg.get("lookback_days") or 60))).astimezone(UTC).isoformat()
    try:
        with httpx.Client(transport=transport, timeout=float(cfg.get("timeout_seconds") or 10)) as client:
            response = client.get(url, params={"since": since}, headers={"Authorization": f"Bearer {token}"})
            response.raise_for_status()
            return response.json(), url
    except (httpx.HTTPError, ValueError) as exc:
        raise ReleaseSourceError(f"AI news releases unreadable ({type(exc).__name__})") from exc


def card_suffix(release: str | None, day: date, rows: list[dict]) -> str:
    """The Events card's actual-time words for one scheduled release on its IST day: ', released 19:00 IST (by
    fed-press-all)', or '' when its announcement was not seen (never a guessed time)."""
    if not release:
        return ""
    for r in rows:
        d = r.get("details") or {}
        if r.get("event_type") == "RELEASE_PUBLISHED" and d.get("release") == release and str(r.get("date"))[:10] == day.isoformat():
            return f", released {r.get('time')} IST (seen on {d.get('by') or 'the issuer feed'})"
    return ""

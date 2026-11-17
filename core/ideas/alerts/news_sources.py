"""T-3738 (committee N-2; SEBI's feed listed nothing all of 16 Nov 2026 and nobody was told): an official news source
with no good read in session is ONE alert of the one alert service, silent, in the alerts panel.

The AI service keeps each feed's health (aiad.news.health; GET {AIAD_URL}/v1/news/sources, capability news/read): its
state, its last answer and (``last_items_at``) its last GOOD read, one whose answer listed items. A feed that answers with
nothing (T-4051: answered, not failing) and a feed that fails both leave the last good read where it was. On a monitor
worker pass this producer reads that list in the background (``kick``: never waits for the AI service) and, for every
official source the collector reads (tier OFFICIAL, state ENABLED: exchange filings, RBI, SEBI, central banks), reports a
NEWS_SOURCE_SILENT alert when, in today's session, it has had no good read for SILENT_AFTER_MINUTES (or three of its
own polling periods, whichever is longer). Time of day comes only from shared.session: the clock starts at the session's
open (a feed read overnight or before the open counts from the open), and nothing is raised on a weekend, a holiday,
outside the session or on a day the calendar cannot verify (fail closed: no alert on a guess). A good read resolves it;
an alert of an earlier session resolves on the next pass in session. One plain sentence names the source and its last
good time. It is not an act-now, service-down or capture-loss alert, so it never makes a sound (web alerts-fx: no sound,
no banner; it stays listed until Seen). Information about the news feed only: it never gates, sizes or changes an idea.
"""
from __future__ import annotations

import asyncio
import logging
import os
import threading
from datetime import datetime, timedelta
from typing import Callable

from ideas import clock as clk
from ideas.alerts import service
from ideas.alerts.model import NOTIFYING, REFRESH, RESOLVE, Fact, parse_time
from ideas.clock import IST, ist_hhmm
from shared.contracts.alert_types import NEWS_SOURCE_SILENT

log = logging.getLogger(__name__)   # routed through shared.observability by the service setup

PRODUCER = "news_sources"
SEVERITY = "action"                  # alerts.yaml ttl: open until the session's end; no tier lists it, so it is never a sound
CATEGORY = "DATA"
SILENT_AFTER_MINUTES = 60            # UNCALIBRATED: no good read this long in session is an alert
POLLS_SILENT = 3                     # ... or three of the source's own polling periods, when that is longer
FETCH_TIMEOUT_S = 2.0                # technical: one read of the AI service never waits longer
CHECK_SECONDS = 300                  # technical: the sources are read at most this often
SEGMENT = "CM_CAS"                   # the cash market's session (shared.session) is the news day's session
VIEW_KEYS = ("source", "name", "last_good_at", "silent_minutes", "what")

_last_check: dict[str, float] = {}
_run_lock = threading.Lock()


# ── the read of the AI service (the only network call; a fake is passed in tests) ──

async def _get() -> dict | None:
    from ideas.loopback_url import service_client
    from shared.contracts.ai_client import client_token
    token = client_token()
    if not token:
        return None
    base = os.getenv("AIAD_URL", "http://127.0.0.1:8766").strip().rstrip("/")
    async with service_client(FETCH_TIMEOUT_S) as client:
        r = await client.get(f"{base}/v1/news/sources", headers={"Authorization": f"Bearer {token}"})
    return r.json() if r.status_code == 200 else None


def fetch() -> dict | None:
    """The AI service's feed health list; None when not set up, down, slow or not 200 (nothing is raised or resolved)."""
    try:
        body = asyncio.run(asyncio.wait_for(_get(), FETCH_TIMEOUT_S + 0.5))
    except Exception as exc:  # noqa: BLE001 - information only: the next pass asks again
        log.warning("The news source check could not read the AI service (%s); it asks again in %s min",
                    type(exc).__name__, CHECK_SECONDS // 60)
        return None
    return body if isinstance(body, dict) and isinstance(body.get("sources"), list) else None


# ── the decision (pure on its inputs; tested with a fixed clock and fake source states) ──

def session_open(now: datetime, schedule=None) -> datetime | None:
    """Today's session open while ``now`` is inside today's session (shared.session), else None: a weekend, a holiday,
    before the open, after the close or an unverified day (fail closed)."""
    import shared.session
    sched = schedule or shared.session.load()
    day = now.astimezone(IST).date()
    if sched.is_trading_day(day) is not True:
        return None
    opened, closed = sched.open_time(day, SEGMENT), sched.close_time(day, SEGMENT)
    if opened is None or closed is None:
        return None
    start, end = sched.at(day, opened), sched.at(day, closed)
    return start if start <= now < end else None


def watched(sources: list) -> list[dict]:
    """The official sources the collector reads: tier OFFICIAL, state ENABLED (a held or unreviewed one is never read)."""
    return [s for s in sources if isinstance(s, dict) and s.get("source_id") and s.get("tier") == "OFFICIAL"
            and s.get("state") == "ENABLED"]


def silent_after(source: dict) -> timedelta:
    poll = source.get("polling_seconds")
    polls = POLLS_SILENT * int(poll) if isinstance(poll, (int, float)) and poll > 0 else 0
    return timedelta(seconds=max(SILENT_AFTER_MINUTES * 60, polls))


def last_good(source: dict) -> datetime | None:
    """Its last read that listed items (``last_items_at``; an AI service before T-3738: its last answer)."""
    return parse_time(source["last_items_at"] if "last_items_at" in source else source.get("last_ok_at"))


def _when(moment: datetime | None, now: datetime) -> str:
    if moment is None:
        return "never"
    local, today = moment.astimezone(IST), now.astimezone(IST).date()
    return ist_hhmm(moment) if local.date() == today else f"{local:%a} {local.day} {local:%b} {ist_hhmm(moment)}"


def title_of(source: dict, good: datetime | None, now: datetime) -> str:
    """The alert's one plain sentence: which source, its last good time."""
    name = str(source.get("name") or source["source_id"])
    if good is None:
        return f"{name}: no good read yet; its stories are missing from News until it answers"
    return f"{name}: no good read since {_when(good, now)}; its newer stories may be missing from News"


def silent(sources: list, now: datetime, opened: datetime) -> list[tuple[dict, datetime | None, int]]:
    """(source, last good read, minutes silent in session) of each watched source silent too long."""
    out = []
    for source in watched(sources):
        good = last_good(source)
        since = max(good, opened) if good is not None else opened
        if now - since >= silent_after(source):
            out.append((source, good, int((now - since).total_seconds() // 60)))
    return out


def report_sources_in(conn, body: dict | None, now: datetime, bus=None, schedule=None) -> dict:
    """One NEWS_SOURCE_SILENT alert per silent official source and session; resolved by a good read or a new session.
    Out of session, or with no answer from the AI service, nothing is raised or resolved."""
    if not isinstance(body, dict) or not isinstance(body.get("sources"), list):
        return {"skipped": "no answer from the AI service"}
    opened = session_open(now, schedule)
    if opened is None:
        return {"skipped": "not in session"}
    session = opened.astimezone(IST).date().isoformat()
    out = {"fired": 0, "resolved": 0}
    current = set()
    for source, good, minutes in silent(body["sources"], now, opened):
        subject = f"news-source:{source['source_id']}#{session}"
        current.add(subject)
        title = title_of(source, good, now)
        detail = {"source": source["source_id"], "name": source.get("name"), "session": session,
                  "last_good_at": good.isoformat() if good else None, "silent_minutes": minutes,
                  "what": "Information about the news feed only; ideas and alerts are unchanged."}
        fact = Fact(kind=NEWS_SOURCE_SILENT, subject=subject, severity=SEVERITY, producer=PRODUCER,
                    producer_ref=f"{NEWS_SOURCE_SILENT}:{source['source_id']}:{session}", at=now, category=CATEGORY,
                    title=title[:200], detail=detail, data_as_of=parse_time(body.get("as_of")), data_source="ai")
        res = service.report_in(conn, fact, now, bus)
        if res["decision"] in NOTIFYING:
            out["fired"] += 1
            log.info("Official news source %s has had no good read since %s: one silent alert raised",
                     detail["name"] or detail["source"], _when(good, now))
        elif res["decision"] == REFRESH:   # still silent: the minutes follow, never a second alert or a sound
            service.restage(conn, res["alert_id"], fact.title, fact.detail, now, renotify=False, bus=bus)
    for row in service.read(conn, open_only=True, now=now, limit=5000):
        if row.get("producer") != PRODUCER or row["subject"] in current:
            continue
        cleared = Fact(kind=row["kind"], subject=row["subject"], severity=SEVERITY, producer=PRODUCER, producer_ref="",
                       at=parse_time(row.get("first_fired_at")) or now, status="cleared")
        if service.report_in(conn, cleared, now, bus)["decision"] == RESOLVE:
            out["resolved"] += 1
            log.info("Official news source alert cleared: %s", row.get("title") or row["subject"])
    return out


def feed_view(detail: dict) -> dict:
    """The compact ``feed`` block of a feed row (the alert box's second line)."""
    return {k: detail.get(k) for k in VIEW_KEYS}


def kick(store, now: datetime, *, fetch: Callable = fetch, mono: float | None = None) -> bool:
    """Start one background check (never two at once, at most every CHECK_SECONDS) and return at once: the monitor pass
    never waits for the AI service. False when not due or a check is already running."""
    from ideas.alerts import news_context
    mono = clk.monotonic() if mono is None else mono
    if not news_context.configured() or mono - _last_check.get("at", float("-inf")) < CHECK_SECONDS:
        return False
    if not _run_lock.acquire(blocking=False):
        return False
    _last_check["at"] = mono

    def run() -> None:
        try:
            body = fetch()
            if body is None:
                return
            with store.connect() as conn:
                if service.has_tables(conn):
                    report_sources_in(conn, body, now, getattr(store, "change_bus", None))
        except Exception:  # noqa: BLE001 - information only: checked again on a later pass
            log.warning("The official news source check failed; it runs again on a later pass", exc_info=True)
        finally:
            _run_lock.release()
    threading.Thread(target=run, name="news-source-check", daemon=True).start()
    return True

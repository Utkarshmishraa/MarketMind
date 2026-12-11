"""T-4118: Drishti news as a source of the one news writer, ADDED next to the scraped feeds (owner 19 Nov 2026: the
Google RSS searches and the site feeds stay as they are).

OFF by default (AIAD_NEWS_DRISHTI=1 switches it on): with the switch off nothing is read, no key is touched and no
request is sent. When on, every AIAD_NEWS_DRISHTI_EVERY_DAYS days (default 3; the app sets 1) at 07:30 IST one news run asks `/v1/news` for the
traded universe (aiad.news.universe.stock_symbols) in groups of 20 symbols (Drishti's limit per request), one page of
up to 50 items per group (AIAD_NEWS_DRISHTI_PAGES, 1 credit per page with results), for the IST days since the last
cadence; every call goes through the one guarded client (aiad.providers.drishti: live balance first, reserve 700, run
budget, daily cap, answer cache, no retries, reconcile after the run). Only the list route is called, never a detail
route (capability matrix 19 Nov 2026).

Mapping (capability matrix and data contracts, measured 19 Nov 2026):
- `date` is the publish time (ISO UTC); our first-seen time is the store's ingested_at and the history's first_seen_at.
- `symbol` may join several companies with ':'; the story is ONE item linked to each company of our universe named
  there (symbol evidence `where: provider`), the others are mentions. T-3738: a link is evidence, not the story's
  subject: its `symbols` (the chips) are the one resolver's answer (aiad.news.entities), and a linked company that is
  not that answer is served as a mention.
- `sentiment` (positive / negative / neutral) is kept as the provider gave it (`provider_sentiment`), never mapped.
- `link` is the publisher's article: the same story from a site feed has the same dedup key (contracts.dedup_key on
  the canonical link) and is stored once.
Each group's check is recorded (news_drishti_checks): CHECKED (items came), NO_NEWS (asked, none), NOT_CHECKED (refused
before sending: switch, key, balance, budget), FAILED (sent once, failed; never retried).
"""
from __future__ import annotations

import json
import logging
import os
import sqlite3
from collections.abc import Callable
from datetime import UTC, datetime, time, timedelta, timezone
from pathlib import Path

from aiad.news import sanitize as clean
from aiad.providers.drishti import contracts as dc

SOURCE_ID = "drishti-news"
SOURCE_NAME = "Drishti news"
ROUTE = "/v1/news"
TICKET = "T-4118"
GROUP_SIZE = 20          # D7 https://drishti.manasija.in/docs/guides/pagination-filtering: at most 20 symbols
PAGE_LIMIT = 50          # D1: the largest page of a list route
SENTIMENTS = {"positive", "negative", "neutral"}   # data contracts 19 Nov 2026: 375 of 375 rows one of these
MORNING = time(7, 30)   # IST: the daily run, 1 h 45 min before the F&O session opens (09:15)
_IST = timezone(timedelta(hours=5, minutes=30), "IST")   # Drishti reads a bare date as an IST day (contracts.to_param)
log = logging.getLogger(__name__)   # routed through shared logging by the service setup

TABLE = """
CREATE TABLE IF NOT EXISTS news_drishti_checks (run_at TEXT NOT NULL, grp INTEGER NOT NULL, symbols TEXT NOT NULL,
    from_day TEXT NOT NULL, to_day TEXT NOT NULL, status TEXT NOT NULL, items INTEGER NOT NULL, note TEXT,
    PRIMARY KEY (run_at, grp));
"""


def _int(name: str, default: int, low: int, high: int) -> int:
    try:
        return max(low, min(high, int(os.environ.get(name, "").strip() or default)))
    except ValueError:
        return default


def enabled() -> bool:
    """The owner's switch, OFF unless AIAD_NEWS_DRISHTI is exactly "1"."""
    return os.environ.get("AIAD_NEWS_DRISHTI", "0").strip() == "1"


def every_days() -> int:
    return _int("AIAD_NEWS_DRISHTI_EVERY_DAYS", 3, 1, 30)


def pages_per_group() -> int:
    return _int("AIAD_NEWS_DRISHTI_PAGES", 1, 1, 5)


def run_credits() -> int:
    """The most one Drishti news run may spend (owner preference, default 20: about 11 groups x 1 page today)."""
    return _int("AIAD_NEWS_DRISHTI_RUN_CREDITS", 20, 0, 300)


def ensure(conn: sqlite3.Connection) -> None:
    conn.executescript(TABLE)


def last_run(conn: sqlite3.Connection) -> datetime | None:
    ensure(conn)
    row = conn.execute("SELECT MAX(run_at) FROM news_drishti_checks").fetchone()
    return datetime.fromisoformat(row[0]) if row and row[0] else None


def _market_day(day) -> bool:
    """A trading day by the one session owner (shared.session: weekends, exchange holidays); no calendar: no run, since
    nothing is spent on a day that cannot be confirmed."""
    try:
        from shared import session
        return session.load().is_trading_day(day)
    except Exception as exc:  # noqa: BLE001 - never raises into the news run
        log.warning("news_drishti_calendar_unavailable reason=%s", exc)
        return False


def due(conn: sqlite3.Connection, now: datetime) -> bool:
    """A run is due once a day at the MORNING time of each trading day (owner 12 Dec 2026: the news is current before the session opens):
    after the latest morning mark, when none was tried since it and every_days() IST days have passed (a refused try
    counts: it waits for the next morning)."""
    last = last_run(conn)
    if last is None:
        return True
    ist = now.astimezone(_IST)
    if not _market_day(ist.date()):
        return False   # owner 12 Dec 2026: weekends and exchange holidays are skipped (nothing trades on them)
    mark = datetime.combine(ist.date(), MORNING, _IST)
    if ist < mark:
        mark -= timedelta(days=1)
    return last < mark and (ist.date() - last.astimezone(_IST).date()).days >= every_days()


def window_start(conn: sqlite3.Connection, today):
    """The first IST day to ask for: every_days() back, or the day of the last try when that is older (a weekend or a
    missed morning is covered), never more than 4 days back (one page per group is all a run pays for)."""
    last = last_run(conn)
    days = every_days()
    if last is not None:
        days = max(days, (today - last.astimezone(_IST).date()).days)
    return today - timedelta(days=min(days, 4))


def groups(symbols: list[str]) -> list[list[str]]:
    return [symbols[i:i + GROUP_SIZE] for i in range(0, len(symbols), GROUP_SIZE)]


def to_report(row: dict, universe: set[str], keyword_map: list[tuple[str, str]]) -> dict | None:
    """One Drishti news row as a raw report of the collector's shape (aiad.news.collector.parse_feed), or None when it
    has no headline or the sanitiser drops it."""
    from aiad.news import collector

    title = dc.known(row.get("title")) or dc.known(row.get("specific_title"))
    if not title:
        return None
    item = clean.sanitize(title, dc.known(row.get("summary")) or "", dc.known(row.get("link")) or "", max_title=260,
                          max_body=500, keep_urls=False)
    if item.dropped:
        return None
    named = dc.symbols(row.get("symbol"))
    linked = [s for s in named if not universe or s in universe]
    publisher = dc.known(row.get("source")) or SOURCE_NAME
    published = dc.parse_time(row.get("date"))
    sentiment = (dc.known(row.get("sentiment")) or "").lower()
    body = f"{item.title} {item.body}"
    tags = collector.story_tags(False, item.title, item.body, keyword_map)
    return {
        "title": item.title,
        "description": item.body or "No summary provided by source.",
        "link": item.url,
        "source": SOURCE_NAME,
        "publisher": publisher,
        "supportingSources": [SOURCE_NAME, publisher],
        "sourceEvidence": [publisher],
        "sourceId": SOURCE_ID,
        "publishedAt": published.isoformat() if published else "",
        "region": "IN",
        # T-3738: the story's symbols are the one resolver's answer, as for every source; Drishti's links are kept as
        # evidence (`where: provider`, what the Drishti view reads) and served as mentions, never as chips
        "tickers": tags["symbols"],
        "symbolEvidence": tags["symbol_evidence"] + [{"symbol": s, "name": s, "where": "provider", "confidence": "high"}
                                                     for s in linked],
        "mentions": [s for s in named if s not in linked][:8],
        "entity": tags["entity"],
        "macroFactors": collector._infer_factors(body),
        "marketCapBucket": collector._infer_market_cap_bucket("IN", linked, body),
        "providerSentiment": sentiment if sentiment in SENTIMENTS else None,
        "providerCategory": (dc.known(row.get("article_type")) or "")[:80] or None,
        "licence": "PROVIDER_API",
    }


def received_at(folder: Path) -> datetime:
    """The UTC time a saved discovery run's answers were received, from its folder name (e.g. 20261118T191545Z)."""
    return datetime.strptime(folder.name, "%Y%m%dT%H%M%SZ").replace(tzinfo=UTC)


def saved_reports(folder: Path, universe: set[str] | None = None) -> list[dict]:
    """The news rows of a saved discovery run (owner 19 Nov 2026: what was paid for once is kept and loaded, 0 credits,
    no request). report.json names each step's route; every `/v1/news` step's <step>.json answer is read."""
    from aiad.news import sources
    from aiad.news import universe as names

    steps = json.loads((folder / "report.json").read_text(encoding="utf-8"))
    known = set(names.stock_symbols()) if universe is None else universe
    keyword_map = sources.keyword_ticker_map()
    out: list[dict] = []
    for step, finding in steps.items():
        answer = folder / f"{step}.json"
        if not isinstance(finding, dict) or finding.get("route") != ROUTE or not answer.is_file():
            continue
        body = json.loads(answer.read_text(encoding="utf-8"))
        rows = body.get("data") if isinstance(body, dict) else None
        out += [r for r in (to_report(row, known, keyword_map) for row in rows or [] if isinstance(row, dict)) if r]
    return out


def load_saved(conn: sqlite3.Connection, folder: Path, *, holder: str = "drishti-saved") -> dict:
    """Load a saved run's news into the news store as first seen at the run's received time, under the writer lease.
    Idempotent (the dedup key and the history's unchanged re-fetch rule): a second load adds nothing new."""
    from aiad.news import collector, history, store

    at = received_at(folder)
    reports = saved_reports(folder)
    if not store.acquire_lease(conn, holder, datetime.now(UTC)):
        return {"status": "BUSY", "reason": "another AI process holds the news writer lease"}
    try:
        new = store.upsert(conn, [(collector.build_story([r]), collector.member_keys([r])) for r in reports], at)
        kept = history.record(conn, reports, at)
    finally:
        store.release_lease(conn, holder, datetime.now(UTC))
    from aiad.news import drishti_facts   # T-4119: the run's results, calls, filings and block deals (company facts)
    facts = drishti_facts.load_saved(conn, folder)
    log.info("news_drishti_saved_loaded folder=%s reports=%s new_stories=%s facts=%s new_facts=%s credits=0", folder.name,
             len(reports), len(new), facts["facts"], facts["new"])
    return {"status": "LOADED", "reports": len(reports), "new": len(new), "history": kept, "facts": facts, "credits": 0}


def _record(conn: sqlite3.Connection, checks: list[dict]) -> None:
    with conn:
        conn.executemany("INSERT OR REPLACE INTO news_drishti_checks VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                         [(c["run_at"], c["group"], ":".join(c["symbols"]), c["from"], c["to"], c["status"],
                           c["items"], c.get("note")) for c in checks])


def _client():
    from aiad.providers.drishti import client as guarded, settings

    budget = guarded.Budget(run_credits=float(run_credits()), daily_credits=settings.daily_cap(),
                            reserve_floor=settings.reserve_floor(), ticket=TICKET)
    return guarded.DrishtiClient(budget, module=__name__)


def run_if_due(conn: sqlite3.Connection, now: datetime, *, make_client: Callable | None = None,
               symbols: list[str] | None = None) -> dict:
    """One Drishti news pass when the switch is on and the cadence is due: {status, reports, checks, credits}. Never
    raises: a problem is a NOT_CHECKED or FAILED check, logged in plain words."""
    if not enabled():
        return {"status": "OFF", "reports": [], "checks": []}
    if not due(conn, now):
        return {"status": "NOT_DUE", "reports": [], "checks": []}
    from aiad.news import sources, universe
    from aiad.providers.drishti import reconcile
    from aiad.providers.drishti.client import Failed, Refused

    wanted = symbols if symbols is not None else universe.stock_symbols()
    today = now.astimezone(_IST).date()
    start = window_start(conn, today)
    stamp = now.astimezone(UTC).isoformat(timespec="microseconds")
    checks = [{"run_at": stamp, "group": i, "symbols": g, "from": start.isoformat(), "to": today.isoformat(),
               "status": "NOT_CHECKED", "items": 0} for i, g in enumerate(groups(wanted))]
    reports: list[dict] = []
    client = None
    try:
        client = (make_client or _client)()
        client.open_balance()   # free; refuses (nothing is spent) when the balance cannot be read
        keyword_map = sources.keyword_ticker_map()
        known = set(wanted)
        for check in checks:
            rows: list[dict] = []
            try:
                for page in range(1, pages_per_group() + 1):
                    body = client.get(ROUTE, {"symbols": check["symbols"], "page": page, "limit": PAGE_LIMIT,
                                              "from": start.isoformat(), "to": dc.to_param(today)},
                                      purpose="news for the news writer")
                    data = body.get("data") if isinstance(body, dict) else None
                    rows += [r for r in data or [] if isinstance(r, dict)]
                    if not (isinstance(body, dict) and body.get("has_next")):
                        break
                check.update(status="CHECKED" if rows else "NO_NEWS")
            except Failed as exc:
                check.update(status="FAILED", note=str(exc)[:300])
            except Refused as exc:
                check.update(status="CHECKED" if rows else "NOT_CHECKED", note=str(exc)[:300])
            got = [r for r in (to_report(row, known, keyword_map) for row in rows) if r]
            check["items"] = len(got)
            reports += got
    except Exception as exc:  # noqa: BLE001 - the RSS run goes on; every unchecked group says why
        for check in checks:
            if check["status"] == "NOT_CHECKED" and not check.get("note"):
                check["note"] = str(exc)[:300]
        log.warning("news_drishti_not_checked reason=%s", exc)
    finally:
        finished = {}
        if client is not None and client.balance is not None:
            finished = reconcile.finish(client)   # free: unknown outcomes matched, real debit recorded
        if client is not None:
            client.close()
    _record(conn, checks)
    counts = {s: sum(1 for c in checks if c["status"] == s) for s in ("CHECKED", "NO_NEWS", "NOT_CHECKED", "FAILED")}
    log.info("news_drishti_run groups=%s checked=%s no_news=%s not_checked=%s failed=%s items=%s estimated=%s real=%s",
             len(checks), counts["CHECKED"], counts["NO_NEWS"], counts["NOT_CHECKED"], counts["FAILED"], len(reports),
             finished.get("estimated"), finished.get("real"))
    return {"status": "RAN", "reports": reports, "checks": checks, "credits": finished}

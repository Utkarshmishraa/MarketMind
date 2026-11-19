"""The news ingestion job (T-1159): the one news writer, moved from core's server scheduler into ai.

`register_writer()` is called by `ai-router serve` and starts the clock (T-1257: the AI app is the one news writer; the
server's old collector and the writer switch are deleted). Each run fetches
one rotating batch of feeds, stores every story once under its dedup key (aliases catch the same story from another
feed), indexes new stories into the knowledge store (RAG) with their dedup key and feed id for citations, records the
run and prunes past retention. `ai-router news ingest` runs one batch by hand; the store's writer lease keeps the two
from writing at the same time.
"""
from __future__ import annotations

import logging
import os
import socket
import threading
from datetime import UTC, datetime

from aiad.news import collector, drishti, filing_match, health, history, official, releases, sources, store, universe

_run_lock = threading.Lock()
_rotation = collector.Rotation(active=int(os.environ.get("AIAD_NEWS_ACTIVE_SOURCES", "24") or 24))
_stop = threading.Event()
_started = False
_start_lock = threading.Lock()


log = logging.getLogger(__name__)   # routed through shared logging by the service setup

DEFAULT_INTERVAL_SECONDS = 900
MIN_INTERVAL_SECONDS = 300   # T-3220: polite to the publishers' feeds at every hour of the day
# T-4080 (17 Nov: the first run after a deploy asked market-data before it answered, and the company-name list waited a whole
# 15-minute turn): after a failed rebuild of that list the next turn comes sooner. The list comes from our own market-data
# service, not a publisher, so a short wait is no load on anyone.
NAMES_RETRY_SECONDS = 120
NAMES_RETRIES = 3


def interval_seconds() -> int:
    """T-3220 (owner 7 Nov 2026: news is gathered whenever the system is on): ONE cadence at every hour, in and out of
    a session, at night, on weekends and holidays. No time of day, session or calendar rule is read here on purpose: the
    feeds are public publisher RSS (never Kite, never a broker credential), so the market's hours do not limit them.
    Only the night rest (the whole stack stops) pauses it."""
    try:
        return max(MIN_INTERVAL_SECONDS, int(os.environ.get("AIAD_NEWS_INTERVAL_SECONDS", str(DEFAULT_INTERVAL_SECONDS))))
    except ValueError:
        return DEFAULT_INTERVAL_SECONDS


def _index_into_knowledge(conn) -> tuple[int, str | None]:
    """New stories into RAG, once each (rag_indexed marks them, so a locked store is retried next run)."""
    from aiad.knowledge import store as knowledge

    pending = store.unindexed(conn)
    done: list[str] = []
    try:
        for held in pending:
            story = store.public_view(held)   # T-4067: an owner-only source's story (BSE) is not put in the shared RAG store
            if story is None:
                done.append(held["dedup_key"])   # marked as handled, so it is not looked at again every run
                continue
            prov = story.get("provenance") or {}
            result = knowledge.ingest_document(
                source_type="news", source_key=story["dedup_key"], title=story["title"],
                body=f'{story.get("summary", "")}\n\nReported by: {", ".join(prov.get("display_sources") or [])}',
                symbol=(story.get("symbols") or [""])[0], source_name=story.get("publisher", ""),
                published_at=story.get("published_at") or story["ingested_at"], url=story.get("url") or "",
                metadata={"dedup_key": story["dedup_key"], "source_id": story["source_id"], "feed_ids": prov.get("feed_ids", []),
                          "schema_version": story["schema_version"], "kind": prov.get("kind", "REPORTED_INFORMATION")})
            if result.get("locked"):
                return len(done), "knowledge store locked; indexing retried next run"
            done.append(story["dedup_key"])
    finally:
        store.mark_indexed(conn, done)
    return len(done), None


def run_once(*, fetch: collector.Fetch | None = None, now: datetime | None = None, holder: str | None = None) -> dict:
    """One batch. Returns the run summary; status OK, DEGRADED (some feeds failed), ERROR (none answered) or BUSY."""
    now = now or datetime.now(UTC)
    holder = holder or f"{socket.gethostname()}:{os.getpid()}"
    if not _run_lock.acquire(blocking=False):
        return {"status": "BUSY", "reason": "a news run is already in progress in this process"}
    try:
        conn = store.connect(timeout=10.0)
        try:
            if not store.acquire_lease(conn, holder, now):
                return {"status": "BUSY", "reason": "another AI process holds the news writer lease"}
            try:
                names = universe.refresh(now)   # T-2775: the tagger's stock names, at most once a day; never raises
                # T-3609: the official feeds (aiad.news.official) join every batch they are due in (their cadence)
                batch = _rotation.select(sources.build_sources()) + official.due(health.last_fetches(conn), now)
                got = collector.collect(batch, **({"fetch": fetch} if fetch else {}),
                                        workers=int(os.environ.get("AIAD_NEWS_FETCH_WORKERS", "6") or 6),
                                        timeout=int(os.environ.get("AIAD_NEWS_SOURCE_TIMEOUT_SECONDS", "4") or 4))
                stories = [(collector.build_story(c), collector.member_keys(c)) for c in got["clusters"] if c]
                # T-4118: Drishti news next to the feeds (OFF by default; its cadence and the credit guard decide), each
                # item a story of its own after the feeds' stories, so the same link from a feed is stored once
                paid = drishti.run_if_due(conn, now)
                stories += [(collector.build_story([r]), collector.member_keys([r])) for r in paid["reports"]]
                reports = got.get("reports", []) + paid["reports"]
                # T-4067: a filing both exchanges publish is one card: the store finds its twin by company, day and words
                matches = {collector.article_key(r): i for r in got.get("reports", []) if r.get("official")
                           and (i := filing_match.info_for(r))}
                joined: dict = {}
                new_keys = store.upsert(conn, stories, now, matches=matches, stats=joined)
                health.record(conn, got["stats"], now)
                kept = history.record(conn, reports, now)   # T-3609: every report as first seen
                kept["releases"] = releases.record(conn, reports, now)   # T-3611: actual release times
                indexed, index_error = _index_into_knowledge(conn)
                ok = sum(1 for s in got["stats"] if s["ok"])
                errors = got["errors"] + ([{"source": "knowledge", "error": index_error}] if index_error else [])
                result = {"status": "OK" if ok and not got["errors"] else "DEGRADED" if ok else "ERROR",
                          "source_ok": ok, "source_total": len(got["stats"]), "raw": got["raw_count"],
                          "failed": [s for s in got["stats"] if not s["ok"]],   # T-4051: named in the run's log line
                          "stored": len(stories), "new": len(new_keys), "indexed": indexed, "errors": errors,
                          "universe": names, "dropped": got.get("dropped", {}),   # T-3220: by the sanitiser, by reason
                          "filing_twins": joined.get("filing_twins", 0),
                          "history": kept, "drishti": {"status": paid["status"], "checks": len(paid["checks"]),
                                                       "items": len(paid["reports"])}}
                # A partly failed batch still counts as fresh data: OK in the run table means "stories arrived".
                store.record_run(conn, now, {**result, "status": "OK" if ok else "ERROR"})
                retention = store.prune(conn, now)   # T-1067: counted, never silent
                result["pruned"], result["retention"] = retention["pruned"], retention
                store.warm_default_window(conn, now)   # T-3099: the next read does not pay for the grouping
                return result
            finally:
                store.release_lease(conn, holder, datetime.now(UTC))
        finally:
            conn.close()
    finally:
        _run_lock.release()


def rag_step() -> dict:
    """T-3109: after a run has let go of the writer lease: embed what is new and ask for the briefings to write ahead
    (aiad.news.briefing.after_run: bounded, resumable; a failure is logged and the page keeps its keyword search)."""
    from aiad.news import briefing

    conn = store.connect(timeout=10.0)
    try:
        return briefing.after_run(conn)
    finally:
        conn.close()


def tick() -> int:
    """One turn of the news clock: a batch, then its RAG step. Returns the seconds to wait before the next turn (the
    same at any hour: interval_seconds). A failure is logged and the clock goes on (T-3220: it was swallowed).
    T-3476 (owner 13 Nov: ai printed nothing to docker logs in 12 h): every turn ends with ONE state line (INFO,
    ``news_state``), so `docker logs` and the Logs page show the service at work, not only its warnings."""
    run: dict = {"status": "FAILED"}
    rag: dict = {"status": "FAILED"}
    try:
        run = run_once() or run
    except Exception:  # noqa: BLE001 - the clock keeps running; the failed run is also a missing OK row
        log.warning("news_run_failed", exc_info=True)
    try:
        rag = rag_step() or rag
    except Exception:  # noqa: BLE001 - a story briefing is extra; it never stops the news clock
        log.warning("news_rag_step_failed", exc_info=True)
    wait = interval_seconds()
    log.info("news_state run=%s new=%s stored=%s sources=%s/%s briefing=%s next_in_s=%s", run.get("status"),
             run.get("new", 0), run.get("stored", 0), run.get("source_ok", 0), run.get("source_total", 0),
             rag.get("status"), wait)
    if run.get("filing_twins"):   # T-4067: how many filings of this run joined their other exchange's card (the match rate)
        log.debug("news_filing_twins count=%s", run["filing_twins"])
    failed = run.get("failed") or []
    if failed:   # T-4051 / T-3869: which feeds did not answer and why, in plain words; the raw rows at debug
        log.warning("news_feeds_not_answering count=%s feeds=%s", len(failed), failed_feeds_words(failed))
        log.debug("news_feeds_not_answering_detail rows=%s",
                  [{k: s.get(k) for k in ("source_id", "kind", "error")} for s in failed])
    return wait


GOOGLE_NAME = "Google News searches"


def failed_feeds_words(failed: list[dict]) -> str:
    """'SEBI updates: the site was busy (HTTP 503), also when asked again; Google News searches (3): no answer within
    4 s': each failing feed by name with its reason, the Google search feeds counted together per reason."""
    groups: dict[tuple[str, str], int] = {}
    for s in failed:
        google = str(s.get("source_id") or "").startswith(health.GOOGLE_PREFIX)
        name = GOOGLE_NAME if google else str(s.get("name") or s.get("source_id") or "a feed")
        reason = str(s.get("error") or "no answer")
        groups[(name, reason)] = groups.get((name, reason), 0) + 1
    return "; ".join(f"{name}{f' ({n})' if name == GOOGLE_NAME else ''}: {reason}"
                     for (name, reason), n in sorted(groups.items(), key=lambda g: (g[0][0] == GOOGLE_NAME, g[0])))


def names_retry_wait(wait: int, failed: bool, *, sleep=None, refresh=None) -> int:
    """T-4080: after a turn whose company-name rebuild failed, only that rebuild is asked again every
    NAMES_RETRY_SECONDS (at most NAMES_RETRIES times, never past the turn's own wait): the feeds are not asked early.
    Returns the seconds still to wait for the next full turn (0 when the clock was stopped). ``sleep(seconds)`` returns
    True when the clock was stopped."""
    sleep = sleep or _stop.wait
    refresh = refresh or universe.refresh
    for _ in range(NAMES_RETRIES):
        if not failed or wait <= NAMES_RETRY_SECONDS:
            break
        if sleep(NAMES_RETRY_SECONDS):
            return 0
        wait -= NAMES_RETRY_SECONDS
        failed = (refresh() or {}).get("status") == "ERROR"
    return wait


def _loop() -> None:
    while True:   # the listed ai news clock (docs/architecture/owners.yaml, T-1159)
        wait = tick()
        if _stop.wait(names_retry_wait(wait, universe.last_rebuild_failed())):
            return


def register_writer() -> bool:
    """Start the news clock in this process (once). Returns True when it started now."""
    global _started
    with _start_lock:
        if _started:
            return False
        _started = True
        _stop.clear()
        threading.Thread(target=_loop, daemon=True, name="aiad-news-ingestion").start()
        return True


def registered() -> bool:
    return _started

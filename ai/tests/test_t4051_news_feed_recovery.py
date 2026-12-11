"""T-4051 (owner 17 Nov 2026: "somewhere i saw bse website is throwing 503--- check all such scrapers and fix them so we
can always have news flowing in without any blocker"). Every news run that day was "partly working" and no line said
which feed failed. Now: a passing failure (busy site, rate limit, timeout) is asked once more after a short pause or the
site's own Retry-After; a long Retry-After or a 429 holds the host so later runs leave it alone; a refusal is never
retried; a well-formed empty feed answered (EMPTY, not failing); the Google search feeds have one health row; each run
names its failing feeds in plain words. Mocked HTTP, a fixed clock and a recording sleeper: no real pause, no network."""
from __future__ import annotations

import email.message
import logging
import socket
import threading
import urllib.error
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import pytest

from aiad.news import collector, health, job, official, store
from aiad.news.source_list import OFFICIAL_SOURCES

T0 = datetime(2026, 11, 17, 4, 0, tzinfo=UTC)   # 09:30 IST
WIRE = {"id": "direct-wire", "name": "Test Wire", "url": "https://wire.example.test/rss", "region": "IN"}
OTHER = {"id": "direct-other", "name": "Other Wire", "url": "https://other.example.test/rss", "region": "IN"}
SEBI = next(s for s in OFFICIAL_SOURCES if s["id"] == "sebi-updates")
RSS = (b'<?xml version="1.0"?><rss><channel><item><title>Infosys wins deal</title><description>x</description>'
       b"<link>https://wire.example.test/a</link><pubDate>Tue, 17 Nov 2026 03:00:00 GMT</pubDate></item></channel></rss>")
# SEBI's feed as read on 17 Nov 2026 ~20:00 IST: a well-formed channel that lists no item
EMPTY_SEBI = (b'<?xml version="1.0" encoding="UTF-8" standalone="no"?><rss version="2.0"><channel><ttl>60</ttl>'
              b"<title>SEBI RSS Feed</title><description>SEBI RSS Feed</description>"
              b"<link>https://www.sebi.gov.in/sebirss.xml</link></channel></rss>")


class Clock:
    def __init__(self, at: datetime) -> None:
        self.at, self.slept = at, []

    def now(self) -> datetime:
        return self.at

    def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.at += timedelta(seconds=seconds)


@pytest.fixture
def clock():
    return Clock(T0)


@pytest.fixture
def manners(clock):
    return collector.Politeness(now=clock.now, sleep=clock.sleep)


@pytest.fixture(autouse=True)
def _static_names(monkeypatch):
    monkeypatch.setattr(collector.cfg, "keyword_ticker_map", lambda: [("infosys", "INFY")])


def _answers(*answers):
    """A fetch that gives each answer in turn (an exception is raised) and counts its calls per feed."""
    calls: dict[str, int] = {}
    queue = list(answers)

    def fetch(source, _timeout):
        calls[source["id"]] = calls.get(source["id"], 0) + 1
        got = queue.pop(0)
        if isinstance(got, Exception):
            raise got
        return got
    return fetch, calls


def _stat(got: dict, source_id: str) -> dict:
    return next(s for s in got["stats"] if s["source_id"] == source_id)


# ---- a passing failure is asked once more, politely ----

def test_a_busy_site_is_asked_once_more_after_a_short_pause_and_its_news_arrives(manners, clock):
    fetch, calls = _answers(collector.http_error(503), RSS)
    got = collector.collect([WIRE], fetch=fetch, manners=manners)
    assert _stat(got, "direct-wire")["ok"] and len(got["reports"]) == 1 and not got["errors"]
    assert calls == {"direct-wire": 2} and clock.slept == [collector.RETRY_PAUSE_SECONDS]   # old: one ask, failed


def test_the_sites_own_short_retry_after_is_the_pause(manners, clock):
    fetch, calls = _answers(collector.http_error(503, retry_after=5.0), RSS)
    got = collector.collect([WIRE], fetch=fetch, manners=manners)
    assert _stat(got, "direct-wire")["ok"] and clock.slept == [5.0] and calls == {"direct-wire": 2}


def test_a_feed_busy_twice_fails_in_plain_words_after_two_asks_only(manners, clock):
    fetch, calls = _answers(collector.http_error(503), collector.http_error(503))
    got = collector.collect([WIRE], fetch=fetch, manners=manners)
    row = _stat(got, "direct-wire")
    assert not row["ok"] and row["kind"] == "BUSY"
    assert row["error"] == "the site was busy (HTTP 503), also when asked again"
    assert calls == {"direct-wire": 2} and clock.slept == [collector.RETRY_PAUSE_SECONDS]


def test_a_timeout_is_asked_once_more(manners, clock):
    fetch, calls = _answers(collector.FeedError("TIMEOUT", "no answer within 4 s"), RSS)
    assert _stat(collector.collect([WIRE], fetch=fetch, manners=manners), "direct-wire")["ok"]
    assert calls == {"direct-wire": 2}


def test_a_refusal_is_never_retried_or_worked_around(manners, clock):
    fetch, calls = _answers(collector.http_error(403))
    row = _stat(collector.collect([WIRE], fetch=fetch, manners=manners), "direct-wire")
    assert not row["ok"] and row["kind"] == "REFUSED" and row["error"] == "the site refused the reader (HTTP 403)"
    assert calls == {"direct-wire": 1} and clock.slept == []


# ---- a long Retry-After or a 429 holds the host: later runs do not ask it ----

def test_a_long_retry_after_holds_the_host_and_the_next_run_leaves_it_alone(manners, clock):
    fetch, calls = _answers(collector.http_error(429, retry_after=600.0), RSS)
    row = _stat(collector.collect([WIRE], fetch=fetch, manners=manners), "direct-wire")
    assert not row["ok"] and row["error"] == ("the site asked us to slow down (HTTP 429); not asked again until "
                                              "09:40 IST")
    assert calls == {"direct-wire": 1} and clock.slept == []
    clock.at = T0 + timedelta(minutes=5)   # the next run, still inside the site's wait: not asked
    second = collector.collect([WIRE, OTHER], fetch=fetch, manners=manners)
    assert calls == {"direct-wire": 1, "direct-other": 1}   # another host is read as usual
    held = _stat(second, "direct-wire")
    assert held["kind"] == "ON_HOLD" and held["error"] == "not asked: the site asked us to wait until 09:40 IST"
    clock.at = T0 + timedelta(minutes=11)   # the wait is over: asked again
    fetch3, calls3 = _answers(RSS)
    assert _stat(collector.collect([WIRE], fetch=fetch3, manners=manners), "direct-wire")["ok"]


def test_a_429_without_retry_after_holds_the_host_for_one_cadence(manners, clock):
    fetch, _ = _answers(collector.http_error(429))
    collector.collect([WIRE], fetch=fetch, manners=manners)
    assert manners.held_until("wire.example.test") == T0 + timedelta(seconds=collector.HOST_HOLD_SECONDS)


def test_at_most_two_reads_of_one_host_at_once(manners):
    gate = manners.gate("news.google.com")
    assert gate.acquire(blocking=False) and gate.acquire(blocking=False)
    assert not gate.acquire(blocking=False)   # a third waits for one of the two
    gate.release()
    gate.release()
    assert manners.gate("news.google.com") is gate and collector.MAX_PER_HOST == 2


def test_feeds_queued_on_a_host_stop_after_another_feed_is_rate_limited(manners):
    sources = [{"id": f"google-{i}", "url": f"https://news.google.com/rss/{i}"} for i in range(6)]
    gate = manners.gate("news.google.com")
    gate.acquire()   # leave one of the two host slots for the feed that receives the 429
    first_started = threading.Event()
    release_first = threading.Event()
    calls = []

    def fetch(source, _timeout):
        calls.append(source["id"])
        first_started.set()
        assert release_first.wait(2)
        raise collector.http_error(429)

    def read(source):
        try:
            collector.fetch_politely(fetch, source, 4, manners)
        except collector.FeedError as exc:
            return exc.kind

    with ThreadPoolExecutor(max_workers=len(sources)) as pool:
        first = pool.submit(read, sources[0])
        assert first_started.wait(2)
        queued = [pool.submit(read, source) for source in sources[1:]]
        release_first.set()
        assert first.result(timeout=2) == "RATE_LIMITED"
        assert [future.result(timeout=2) for future in queued] == ["ON_HOLD"] * 5
    gate.release()

    assert calls == ["google-0"]


# ---- the real reader's answers in words ----

def _raise(exc):
    def urlopen(*_a, **_k):
        raise exc
    return urlopen


def test_the_http_reader_turns_a_503_with_retry_after_into_a_busy_answer(monkeypatch):
    headers = email.message.Message()
    headers["Retry-After"] = "120"
    monkeypatch.setattr(collector.urllib.request, "urlopen",
                        _raise(urllib.error.HTTPError(WIRE["url"], 503, "Service Unavailable", headers, None)))
    with pytest.raises(collector.FeedError) as err:
        collector._http_fetch(WIRE, 4)
    assert (err.value.kind, err.value.status, err.value.retry_after) == ("BUSY", 503, 120.0)
    assert str(err.value) == "the site was busy (HTTP 503)"


@pytest.mark.parametrize("exc, kind, words", [
    (urllib.error.URLError(socket.timeout("timed out")), "TIMEOUT", "no answer within 4 s"),
    (TimeoutError("read timed out"), "TIMEOUT", "no answer within 4 s"),
    (urllib.error.URLError(ConnectionRefusedError()), "CONNECTION", "could not connect to the site"),
    (ConnectionResetError(), "CONNECTION", "the connection dropped"),
])
def test_the_http_reader_names_timeouts_and_connection_failures(monkeypatch, exc, kind, words):
    monkeypatch.setattr(collector.urllib.request, "urlopen", _raise(exc))
    with pytest.raises(collector.FeedError) as err:
        collector._http_fetch(WIRE, 4)
    assert (err.value.kind, str(err.value), err.value.transient) == (kind, words, True)


def test_retry_after_reads_seconds_and_an_http_date():
    assert collector.retry_after_seconds("30", T0) == 30.0
    assert collector.retry_after_seconds("Tue, 17 Nov 2026 04:02:00 GMT", T0) == 120.0
    assert collector.retry_after_seconds("soon", T0) is None and collector.retry_after_seconds(None, T0) is None


# ---- an empty but well-formed feed answered ----

@pytest.fixture
def conn(tmp_path, monkeypatch):
    monkeypatch.setenv("AIAD_NEWS_DB", str(tmp_path / "news.sqlite3"))
    c = store.connect()
    yield c
    c.close()


def test_an_empty_official_feed_answered_and_shows_empty_not_failing(conn, manners):
    fetch, _ = _answers(EMPTY_SEBI)
    got = collector.collect([SEBI], fetch=fetch, manners=manners)
    row = _stat(got, "sebi-updates")
    assert row["ok"] and row["empty"] and row["fetched"] == 0 and not got["errors"]   # old: "no RSS items", failing
    health.record(conn, got["stats"], T0)
    assert {r["source_id"]: r["health"] for r in health.view(conn, T0)}["sebi-updates"] == "EMPTY"


def test_an_empty_publisher_feed_answered_but_xml_that_is_no_feed_still_fails(manners):
    fetch, _ = _answers(b"<rss><channel><title>x</title></channel></rss>", b"<error>maintenance</error>")
    got = collector.collect([WIRE], fetch=fetch, manners=manners)
    assert _stat(got, "direct-wire")["ok"]
    got = collector.collect([WIRE], fetch=fetch, manners=manners)
    assert not _stat(got, "direct-wire")["ok"] and _stat(got, "direct-wire")["kind"] == "BAD_FEED"
    with pytest.raises(ValueError, match="no RSS items"):
        official.parse_feed(SEBI, b"<error>maintenance</error>", [])


# ---- the Google search feeds have one health row ----

def test_the_google_search_feeds_are_one_row_with_their_last_good_answer_and_failures(conn):
    stats = [{"source_id": "google-in-001", "name": "Google India Feed 001", "ok": True, "fetched": 30,
              "last_item_at": "2026-11-17T03:50:00+00:00"},
             {"source_id": "google-in-002", "name": "Google India Feed 002", "ok": True, "fetched": 25},
             {"source_id": "google-global-003", "name": "Google Global Feed 003", "ok": False, "fetched": 0,
              "error": "the site was busy (HTTP 503), also when asked again"}]
    health.record(conn, stats, T0)
    row = {r["source_id"]: r for r in health.view(conn, T0)}["google-news"]   # old: no row; 3 feeds unseen
    assert row["health"] == "DEGRADED" and row["tier"] == "AGGREGATOR" and row["last_ok_at"] == T0.isoformat()
    assert row["feeds_read"] == 3 and row["feeds_failing"] == 1
    assert row["last_error"] == "1 of 3 searches failing; newest: the site was busy (HTTP 503), also when asked again"
    assert row["error_history"][0]["error"].startswith("the site was busy")
    health.record(conn, [dict(s, ok=False, error="no answer within 4 s") for s in stats], T0 + timedelta(minutes=15))
    assert {r["source_id"]: r for r in health.view(conn, T0)}["google-news"]["health"] == "FAILING"


# ---- each run names its failing feeds in plain words ----

def test_the_run_line_names_each_failing_feed_and_counts_the_google_searches():
    failed = [{"source_id": "sebi-updates", "name": "SEBI updates", "error": "the site was busy (HTTP 503)"},
              {"source_id": "google-in-004", "name": "Google India Feed 004", "error": "no answer within 4 s"},
              {"source_id": "google-global-009", "name": "Google Global Feed 009", "error": "no answer within 4 s"}]
    assert job.failed_feeds_words(failed) == ("SEBI updates: the site was busy (HTTP 503); "
                                              "Google News searches (2): no answer within 4 s")


def test_tick_warns_once_naming_the_failing_feeds(monkeypatch, caplog):
    failed = [{"source_id": "nse-announcements", "name": "NSE corporate announcements", "ok": False,
               "error": "the site was busy (HTTP 503), also when asked again", "kind": "BUSY"}]
    monkeypatch.setattr(job, "run_once", lambda: {"status": "DEGRADED", "new": 1, "stored": 9, "source_ok": 25,
                                                  "source_total": 26, "failed": failed})
    with caplog.at_level(logging.INFO, logger=job.__name__):
        job.tick()
    warns = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert warns == ["news_feeds_not_answering count=1 feeds=NSE corporate announcements: the site was busy (HTTP 503), "
                     "also when asked again"]   # old: the INFO count line only
    caplog.clear()
    monkeypatch.setattr(job, "run_once", lambda: {"status": "OK", "source_ok": 26, "source_total": 26, "failed": []})
    with caplog.at_level(logging.INFO, logger=job.__name__):
        job.tick()
    assert not [r for r in caplog.records if r.levelno == logging.WARNING]

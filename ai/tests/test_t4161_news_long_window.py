"""T-4161 (live 19 Nov 2026: choosing '30 days' on News emptied the page, "the AI news store could not be read
(OperationalError)"). Root cause: the window read asked SQLite to sort whole story rows (ORDER BY COALESCE(published_at,
'') DESC LIMIT n, an order no index gives), SQLite did that in a temporary b-tree written to /tmp, and the ai container's
/tmp is a 64 MB tmpfs: a 30-day window's rows did not fit ("database or disk is full"). Reproduced with these 24,800
reports and SQLITE_TMPDIR on a 64 MB tmpfs: the old read failed at 720 hours and passed at 336.
The rule tested here: no read of stored stories sorts them in temporary space, at any store size."""
import json
import logging
import sqlite3
from datetime import UTC, datetime, timedelta

import pytest

from aiad.news import contracts, extract, sources, store
from aiad.news.contracts import dedup_key

NOW = datetime(2026, 11, 19, 4, 0, tzinfo=UTC)
PER_DAY, DAYS = 800, 31   # the size that overflowed the 64 MB temporary space in the reproduction


def stored_report(i: int, published: str | None, template: dict) -> tuple:
    link = f"https://x.test/story/{i}"
    title = f"Report {i}: order book update number {i} from the company's filing"
    at = published or NOW.isoformat()
    story = {**template, "dedup_key": dedup_key(link, title, "Mint"), "url": link, "title": title, "published_at": published,
             "ingested_at": at, "last_seen_at": at, "summary": f"paragraph {i} of the report " * 40}
    return (story["dedup_key"], published, at, at, "IN", json.dumps(story))


@pytest.fixture
def conn(tmp_path, monkeypatch):
    monkeypatch.setenv("AIAD_NEWS_DB", str(tmp_path / "news.sqlite3"))
    monkeypatch.setattr(sources, "_universe", lambda: (list(sources.STATIC_KEYWORD_MAP), [], []))
    store._WINDOWS.clear()
    db = store.connect()
    yield db
    db.close()
    store._WINDOWS.clear()


def fill(conn, rows: list[tuple]) -> None:
    with conn:
        conn.executemany(
            "INSERT INTO news_items (dedup_key, published_at, ingested_at, last_seen_at, region, source_count, "
            "market_cap_bucket, payload_json) VALUES (?, ?, ?, ?, ?, 1, 'LARGE', ?)", rows)


def template() -> dict:
    return contracts.NewsEvidence(
        dedup_key="0" * 32, source_id="mint-markets", url="https://x.test/0", title="t", publisher="Mint",
        published_at=NOW.isoformat(), ingested_at=NOW.isoformat(), last_seen_at=NOW.isoformat(), region="IN",
        provenance={"feed_ids": ["mint-markets"], "sources": ["Mint"], "display_sources": ["Mint"], "source_count": 1},
    ).model_dump(mode="json")


def live_size_rows() -> list[tuple]:
    base = template()
    return [stored_report(i, (NOW - timedelta(minutes=i * 1440 / PER_DAY)).isoformat(), base) for i in range(PER_DAY * DAYS)]


def sorted_in_temp_space(conn, read) -> list[str]:
    """The statements ``read`` ran over the stored stories that SQLite answers by sorting rows in a temporary b-tree."""
    seen: list[str] = []
    conn.set_trace_callback(seen.append)
    try:
        read()
    finally:
        conn.set_trace_callback(None)
    over_stories = [sql for sql in seen if sql.lstrip().upper().startswith("SELECT") and "payload_json" in sql
                    and "news_items" in sql]
    assert over_stories, "the read asked the store for no story"
    return [sql[:160] for sql in over_stories
            if any("TEMP B-TREE" in row[3] for row in conn.execute("EXPLAIN QUERY PLAN " + sql).fetchall())]


def test_the_30_day_read_on_a_store_of_the_live_size_answers_without_temporary_space(conn, monkeypatch):
    fill(conn, live_size_rows())
    monkeypatch.setattr("aiad.news.grouping.group_stories", lambda stories: [[s] for s in stories])   # the read, not the grouping
    answers = []
    assert sorted_in_temp_space(conn, lambda: answers.append(store.page(conn, window_hours=720, limit=18, now=NOW))) == []
    body = answers[0]
    assert body["total"] == PER_DAY * 30 + 1 and body["page"]["returned"] == 18   # every report of the 30 days, to the minute
    assert [s["title"].split(":")[0] for s in body["items"][:3]] == ["Report 0", "Report 1", "Report 2"]   # newest first


def test_the_symbol_count_and_filing_reads_do_not_sort_stories_in_temporary_space(conn):
    fill(conn, live_size_rows()[:400])
    assert sorted_in_temp_space(conn, lambda: store.symbol_counts(conn, window_hours=24, now=NOW)) == []
    assert sorted_in_temp_space(conn, lambda: extract.filings_for(conn, "SBIN", days=30, now=NOW)) == []


def test_newest_rows_are_newest_first_with_the_undated_last_inside_the_limit(conn):
    base = template()
    rows = [stored_report(i, (NOW - timedelta(hours=i)).isoformat(), base) for i in range(1, 6)]
    rows += [stored_report(10, None, base), stored_report(11, None, base)]
    fill(conn, list(reversed(rows)))
    since = (NOW - timedelta(hours=3, minutes=30)).isoformat()

    def numbers(found: list[tuple]) -> list[int]:
        return [int(json.loads(r[0])["title"].split(":")[0].split()[1]) for r in found]

    assert numbers(store.newest_rows(conn, 50))[:5] == [1, 2, 3, 4, 5]
    assert sorted(numbers(store.newest_rows(conn, 50))[5:]) == [10, 11]            # undated: after every dated report
    assert numbers(store.newest_rows(conn, 50, since=since))[:3] == [1, 2, 3]       # older than `since` left out ...
    assert sorted(numbers(store.newest_rows(conn, 50, since=since))[3:]) == [10, 11]   # ... the undated kept
    assert numbers(store.newest_rows(conn, 4)) == [1, 2, 3, 4]                       # the limit counts dated first
    assert len(store.newest_rows(conn, 6)) == 6
    assert numbers(store.newest_rows(conn, 50, where="payload_json LIKE ?", args=('%"Report 3:%',))) == [3]


def test_a_read_the_store_cannot_answer_is_logged_with_sqlites_own_words(caplog):
    with caplog.at_level(logging.WARNING, logger="aiad.news.store"):
        reason = store.unreadable(sqlite3.OperationalError("database or disk is full"))
    assert reason == "the AI news store could not be read (OperationalError)"
    assert "database or disk is full" in caplog.text

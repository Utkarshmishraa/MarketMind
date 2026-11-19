"""T-4212 / T-4214 (perf capture 19 Nov 2026 16:19-18:06 IST: 'read news' 5.3 s and /news settled 3.3 s against 0.5 s and
3 s; broker /news 970 ms). The News page asks ai for one page of the feed and up to six pages of the reads of your names
(about=, 200 stories a page). Measured on a 3,600-story store with 60 names (this test's shape, scratch benchmark):
the six pages took 1.17 s warm. Two repeated costs, both pure in what a read already holds:
  * the name list the resolver reads (the universe file's path, copies of the name lists, a hash of them) was looked up
    once per STORY checked and once per group on the page: 36,000 times for 5 pages, 2.8 s of a 3.8 s profile;
  * which groups a reader may see and which of them are news (owner-only check, not-news patterns over ~4,000 groups)
    was redone for every page of the same window.
Now: one lookup per read; the visible groups are kept per window object. Six pages: 0.31 s. Counts, not clocks."""
import json
from datetime import UTC, datetime, timedelta

import pytest

from aiad.news import contracts, grouping, sources, store
from aiad.news.contracts import dedup_key

NOW = datetime(2026, 11, 19, 12, 0, tzinfo=UTC)
COMPANIES = ["State Bank of India", "Reliance Industries", "Infosys", "Tata Power", "ITC"]


@pytest.fixture
def conn(tmp_path, monkeypatch):
    monkeypatch.setenv("AIAD_NEWS_DB", str(tmp_path / "news.sqlite3"))
    monkeypatch.setattr(sources, "_universe", lambda: (list(sources.STATIC_KEYWORD_MAP), [], []))
    store._WINDOWS.clear()
    store._VISIBLE.clear()
    db = store.connect()
    template = contracts.NewsEvidence(
        dedup_key="0" * 32, source_id="mint-markets", url="https://x.test/0", title="t", publisher="Mint",
        published_at=NOW.isoformat(), ingested_at=NOW.isoformat(), last_seen_at=NOW.isoformat(), region="IN",
        provenance={"feed_ids": ["mint-markets"], "sources": ["Mint"], "display_sources": ["Mint"], "source_count": 1},
    ).model_dump(mode="json")
    rows = []
    for i in range(60):
        at = (NOW - timedelta(minutes=i * 10)).isoformat()
        title = f"{COMPANIES[i % 5]} order win number {i}"
        link = f"https://x.test/s/{i}"
        story = {**template, "dedup_key": dedup_key(link, title, "Mint"), "url": link, "title": title, "published_at": at,
                 "ingested_at": at, "last_seen_at": at, "symbols": [["SBIN", "RELIANCE", "INFY", "TATAPOWER", "ITC"][i % 5]]}
        rows.append((story["dedup_key"], at, at, at, "IN", json.dumps(story)))
    with db:
        db.executemany("INSERT INTO news_items (dedup_key, published_at, ingested_at, last_seen_at, region, source_count, "
                       "market_cap_bucket, payload_json) VALUES (?, ?, ?, ?, ?, 1, 'LARGE', ?)", rows)
    yield db
    db.close()
    store._WINDOWS.clear()
    store._VISIBLE.clear()


def test_a_read_looks_the_name_list_up_once_not_once_per_story(conn, monkeypatch):
    calls = []
    real = sources.keyword_ticker_map
    monkeypatch.setattr(sources, "keyword_ticker_map", lambda: calls.append(1) or real())
    page = store.page(conn, region="ALL", window_hours=72, limit=20, about="SBIN,RELIANCE,ITC", now=NOW)
    assert page["total"] == 36 and len(page["items"]) == 20
    assert len(calls) == 2          # one for the filter, one for the page's tags; old: one per group of the page (20)


def test_the_groups_a_reader_may_see_are_kept_for_the_window_not_rebuilt_per_page(conn, monkeypatch):
    built = []
    real = grouping.is_not_news
    monkeypatch.setattr(grouping, "is_not_news", lambda story: built.append(1) or real(story))
    for offset in (0, 20, 40):
        store.page(conn, region="ALL", window_hours=72, limit=20, offset=offset, now=NOW)
    first = len(built)
    assert first > 0 and len(built) == first                       # the 2nd and 3rd pages checked no group again
    store.page(conn, region="ALL", window_hours=72, limit=20, now=NOW, owner=True)
    assert len(built) == 2 * first                                  # the owner's view is its own entry
    store._WINDOWS.clear()                                          # the store changed: a new window object
    store.page(conn, region="ALL", window_hours=72, limit=20, now=NOW)
    assert len(built) == 3 * first

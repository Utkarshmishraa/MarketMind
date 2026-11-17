"""T-3210 / T-3224 (perf probe 11 Nov 2026: the News page's "about" read took 0.9-1.3 s in session): the tag check
(every keyword-map name as a regex over each report's headline and lede) ran for every report on every page read. Its
answer depends only on that text and the map, so a second read of the same stories runs no tag check; a changed map or
a changed headline is checked again. Counted calls on fixed data, no timing."""
import json
from datetime import UTC, datetime, timedelta

import pytest

from aiad.news import collector, contracts, sources, store
from aiad.news.contracts import dedup_key

NOW = datetime(2026, 11, 11, 6, 0, tzinfo=UTC)


def report(title: str, publisher: str, hours: float, symbols: tuple[str, ...] = ()) -> dict:
    link = f"https://x.test/{abs(hash((title, publisher)))}"
    at = (NOW - timedelta(hours=hours)).isoformat()
    return contracts.NewsEvidence(
        dedup_key=dedup_key(link, title, publisher), source_id="mint-markets", url=link, title=title, publisher=publisher,
        published_at=at, ingested_at=at, last_seen_at=at, region="IN", symbols=list(symbols), summary="",
        symbol_evidence=[{"symbol": s, "name": s.lower(), "where": "headline", "confidence": "high"} for s in symbols],
        provenance={"feed_ids": ["mint-markets"], "sources": [publisher], "display_sources": [publisher], "source_count": 1},
    ).model_dump(mode="json")


@pytest.fixture
def conn(tmp_path, monkeypatch):
    monkeypatch.setenv("AIAD_NEWS_DB", str(tmp_path / "news.sqlite3"))
    keyword_map = list(sources.STATIC_KEYWORD_MAP)
    monkeypatch.setattr(sources, "_universe", lambda: (keyword_map, [], []))   # (names, queries, shared names)
    store._WINDOWS.clear()
    store._TAGS.clear()
    db = store.connect()
    stories = [report("Infosys shares rise after results", "Mint", 1, ("INFY",)),
               report("Reliance Industries plans new energy unit", "Mint", 2, ("RELIANCE",)),
               report("HDFC Bank raises deposit rates", "Mint", 3, ("HDFCBANK",))]
    with db:
        db.executemany(
            "INSERT INTO news_items (dedup_key, published_at, ingested_at, last_seen_at, region, source_count, "
            "market_cap_bucket, payload_json) VALUES (?, ?, ?, ?, ?, 1, 'LARGE', ?)",
            [(s["dedup_key"], s["published_at"], s["ingested_at"], s["last_seen_at"], s["region"], json.dumps(s))
             for s in stories])
    yield db, keyword_map
    db.close()
    store._WINDOWS.clear()
    store._TAGS.clear()


@pytest.fixture
def tag_calls(monkeypatch):
    calls = []
    real = collector.story_tags   # owner 16 Nov 2026: the read's one tag check (main stock and mentions)

    def counted(*args, **kwargs):
        calls.append(args[1])
        return real(*args, **kwargs)
    monkeypatch.setattr(collector, "story_tags", counted)
    return calls


def test_a_second_read_of_the_same_stories_runs_no_tag_check(conn, tag_calls):
    db, _ = conn
    first = store.page(db, region="IN", limit=60, now=NOW)
    assert len(tag_calls) == 3
    second = store.page(db, region="IN", limit=60, now=NOW)
    assert len(tag_calls) == 3                        # old behaviour: 6, every report re-tagged on every read
    assert second["items"] == first["items"]
    assert {s for item in second["items"] for s in item["symbols"]} == {"INFY", "RELIANCE", "HDFCBANK"}


def test_a_changed_keyword_map_checks_the_tags_again(conn, tag_calls):
    db, keyword_map = conn
    store.page(db, region="IN", limit=60, now=NOW)
    keyword_map[:] = [kw for kw in keyword_map if kw[1] != "INFY"]   # the universe file changed: INFY left it
    body = store.page(db, region="IN", limit=60, now=NOW)
    assert len(tag_calls) == 6
    assert "INFY" not in {s for item in body["items"] for s in item["symbols"]}


def test_a_kept_answer_is_never_changed_by_its_reader(conn):
    db, _ = conn
    body = store.page(db, region="IN", limit=60, now=NOW)
    for item in body["items"]:
        for evidence in item["symbol_evidence"]:
            evidence["symbol"] = "CHANGED"
    again = store.page(db, region="IN", limit=60, now=NOW)
    assert "CHANGED" not in {e["symbol"] for item in again["items"] for e in item["symbol_evidence"]}

"""T-2493: the AI library's speed and relevance (docs/reviews/2026-10-31-rag-research.md sections E, F, J).

Root causes and what fails on the old code:
1. A point-in-time ('as of') search loaded EVERY revision available then, re-chunked and re-hashed it in Python and
   ranked it in a throwaway in-memory FTS (1.9 s at 12k, 3.4 s at 27k revisions). Now revisions are chunked once into
   an indexed table with their validity interval; one as-of search reads at most one page of rows. Old code: 30,000
   candidates and 30,000 chunkings per search.
2. Every ingest ran DELETE FROM rag_query_cache (1 hit in 33 live). Now cached answers are keyed by the generation of
   what they read. Old code: a TCS search is a miss after a RELIANCE story arrives.
3. Desk sources: ITC got "ITC Hotels" stories, CGPOWER got a budget story through a wrong tag, one title twice, a story
   from 2017, and news under two names (680 headlines in both). Old code: all of these pass.
4. The retired NIFTY engine's records were searched. Old code: a plain search returns them.
SIMULATED data only; fixed clocks.
"""
from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import pytest

from aiad.intelligence import library
from aiad.knowledge import store

NOW = datetime(2026, 10, 30, 6, 0, tzinfo=UTC)


@pytest.fixture
def kstore(tmp_path, monkeypatch):
    monkeypatch.setenv("AIAD_KNOWLEDGE_DB", str(tmp_path / "k.sqlite3"))
    store.ensure_rag_schema()
    return monkeypatch


def news(monkeypatch, key, title, symbol, published, *, body="SIMULATED body", url=None, source_type="news",
         indexed=None):
    monkeypatch.setattr(store, "_now_iso", lambda: indexed or (NOW - timedelta(minutes=5)).isoformat())
    return store.ingest_document(source_type=source_type, source_key=key, title=title, body=body, symbol=symbol,
                                 source_name="SIMULATED wire", published_at=published,
                                 url=url if url is not None else f"https://example.test/{key}")


def ago(days: float) -> str:
    return (NOW - timedelta(days=days)).isoformat()


# ---- 1. point-in-time index ----

DOCS, VERSIONS = 10_000, 3     # 30,000 revisions
DAY0 = datetime(2026, 10, 1, tzinfo=UTC)


def _write_30k_versions() -> None:
    """10,000 documents x 3 versions, written straight into the immutable revision table (as a store that has been
    running for weeks holds them); version v of a document is available from DAY0 + v days."""
    rows, current = [], []
    for i in range(DOCS):
        for v in range(VERSIONS):
            at = (DAY0 + timedelta(days=v, seconds=i)).isoformat()
            rows.append((f"evaluation:d{i}", f"h{i}-{v}", f"SIMULATED Co{i % 400} update v{v}",
                         f"SIMULATED filing {i} version{v} margin outlook steady", f"S{i % 400}", "evaluation",
                         "SIMULATED", f"https://example.test/{i}", (DAY0 - timedelta(hours=1)).isoformat(), "{}", at))
        current.append(rows[-1])
    with store._connect_db() as conn:
        conn.executemany("INSERT INTO rag_revisions VALUES (?,?,?,?,?,?,?,?,?,?,?)", rows)
        conn.executemany("""INSERT INTO rag_documents (document_id, source_type, source_key, title, body, url, symbol,
            source_name, published_at, content_hash, metadata_json, chunk_count, indexed_at, updated_at, last_seen_at)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,1,?,?,?)""",
                         [(r[0], "evaluation", r[0].split(":")[1], r[2], r[3], r[7], r[4], r[6], r[8], r[1], r[9],
                           r[10], r[10], r[10]) for r in current])
        conn.commit()


def test_an_as_of_search_over_30000_versions_reads_one_page_and_never_rechunks(tmp_path, monkeypatch):
    monkeypatch.setenv("AIAD_KNOWLEDGE_DB", str(tmp_path / "big.sqlite3"))
    store.ensure_rag_schema()
    _write_30k_versions()
    store._READY_PATHS.clear()          # a restart: the start-up indexes the revisions it lacks, once
    store.ensure_rag_schema()
    with store._connect_db() as conn:
        assert conn.execute("SELECT COUNT(DISTINCT document_id || content_hash) FROM rag_revision_chunks").fetchone()[0] \
            == DOCS * VERSIONS
    store._READY_PATHS.clear()
    with store._connect_db() as conn:   # a second start-up finds nothing missing
        assert store._sync_revision_index(conn) == 0

    chunked, read = [], []
    real_chunk, real_fetch = store._chunk_text, store._fetch_candidates
    monkeypatch.setattr(store, "_chunk_text", lambda text: chunked.append(1) or real_chunk(text))
    monkeypatch.setattr(store, "_fetch_candidates", lambda *a, **k: read.append(real_fetch(*a, **k)) or read[-1])
    as_of = (DAY0 + timedelta(days=1, hours=12)).isoformat()     # version 1 is current then, version 2 is not yet
    out = store.search_knowledge("margin outlook version1", limit=5, source_type="evaluation", as_of=as_of)

    assert chunked == []                                         # old code: one chunking per revision (30,000)
    assert len(read[0]) <= store._candidate_page(5)              # old code: 30,000 candidates
    assert out["count"] == 5
    assert all(r["title"].endswith("v1") for r in out["results"])   # the version current at as_of, never a later one
    assert all(c["indexedAt"] <= as_of for r in out["results"] for c in r["citations"])


def test_a_new_version_closes_the_old_one_and_both_stay_searchable_at_their_time(kstore):
    news(kstore, "rev", "SIMULATED Co guidance steady", "SIMCO", ago(3), indexed=ago(2))
    news(kstore, "rev", "SIMULATED Co guidance raised", "SIMCO", ago(1), indexed=ago(0.5))
    then = store.search_knowledge("guidance", as_of=ago(1.5))
    later = store.search_knowledge("guidance", as_of=ago(0.1))
    assert [r["title"] for r in then["results"]] == ["SIMULATED Co guidance steady"]
    assert [r["title"] for r in later["results"]] == ["SIMULATED Co guidance raised"]
    with store._connect_db() as conn:
        assert [row[0] != "" for row in conn.execute(
            "SELECT valid_to FROM rag_revision_chunks WHERE document_id = 'news:rev' ORDER BY available_at")] == [True, False]


# ---- 2. the query cache survives unrelated documents ----

def test_a_new_story_invalidates_only_the_searches_that_could_have_read_it(kstore):
    news(kstore, "r1", "Reliance results SIMULATED", "RELIANCE", ago(1))
    news(kstore, "t1", "TCS deal SIMULATED", "TCS", ago(1))
    assert store.search_knowledge("TCS", symbol="TCS")["cache"]["hit"] is False
    assert store.search_knowledge("TCS", symbol="TCS")["cache"]["hit"] is True
    past = store.search_knowledge("results", as_of=ago(0.5))
    assert past["cache"]["hit"] is False and store.search_knowledge("results", as_of=ago(0.5))["cache"]["hit"] is True
    store.search_knowledge("SIMULATED")
    news(kstore, "r2", "Reliance new plant SIMULATED", "RELIANCE", ago(0.1), indexed=NOW.isoformat())
    assert store.search_knowledge("TCS", symbol="TCS")["cache"]["hit"] is True        # old code: wiped -> miss
    assert store.search_knowledge("results", as_of=ago(0.5))["cache"]["hit"] is True    # the past cannot change
    reliance = store.search_knowledge("Reliance", symbol="RELIANCE")
    assert reliance["cache"]["hit"] is False and reliance["count"] == 2
    assert store.search_knowledge("SIMULATED")["cache"]["hit"] is False                 # a search over everything
    store.purge_source_type("news")
    assert store.search_knowledge("TCS", symbol="TCS")["cache"]["hit"] is False         # a purge touches every symbol


def test_a_story_that_changes_symbol_invalidates_both_symbols(kstore):
    news(kstore, "x", "SIMULATED story", "AAA", ago(1))
    assert store.search_knowledge("SIMULATED", symbol="AAA")["count"] == 1
    news(kstore, "x", "SIMULATED story", "BBB", ago(1))
    assert store.search_knowledge("SIMULATED", symbol="AAA")["count"] == 0


# ---- 3a. a source must name the company ----

def test_itc_never_gets_itc_hotels_and_a_wrong_tag_without_the_name_is_dropped(kstore):
    news(kstore, "i1", "ITC Q2 profit rises on cigarette volumes", "ITC", ago(1))
    news(kstore, "i2", "ITC Hotels shares jump after strong quarter", "ITC", ago(1))      # wrong tag from the feed
    news(kstore, "i3", "ITC Hotels opens new property", "", ago(1), body="ITC Hotels expands in Goa")
    news(kstore, "c1", "Budget 2026: what LTCG changes mean for investors", "CGPOWER", ago(1),
         body="Capital gains tax slabs and the new regime explained")
    news(kstore, "c2", "CGPOWER wins railway order", "CGPOWER", ago(2), body="CGPOWER bags a SIMULATED order")
    itc = [d["title"] for d in library.find_documents(store.search_knowledge, "ITC", NOW, 5)]
    assert itc == ["ITC Q2 profit rises on cigarette volumes"]
    cg = [d["title"] for d in library.find_documents(store.search_knowledge, "CGPOWER", NOW, 5)]
    assert cg == ["CGPOWER wins railway order"]


def test_an_index_story_counts_by_its_name_and_tag_alias():
    names = [("nifty", "NIFTY50"), ("bank nifty", "NIFTYBANK")]
    assert library.about({"title": "Nifty ends higher"}, "NIFTY", names)
    assert library.about({"title": "Bank Nifty slips"}, "BANKNIFTY", names)
    assert not library.about({"title": "Bank Nifty slips"}, "NIFTY", names)   # Bank Nifty is not the Nifty 50
    assert library.about({"title": "Markets", "citations": [{"excerpt": "the nifty rose 1%"}]}, "NIFTY", names)


# ---- 3b. one story once ----

def test_one_story_under_two_names_or_two_feeds_is_listed_once(kstore):
    with pytest.MonkeyPatch.context() as legacy:   # one copy under the OLD name, as the server wrote it 12-21 Oct
        legacy.setattr(store, "SOURCE_TYPE_ALIASES", {})
        news(kstore, "old", "Bank of Baroda Q2 net profit up 20% - Moneycontrol", "BANKBARODA", ago(2.0),
             url="https://www.moneycontrol.com/news/bob-q2.html?utm_source=rss", source_type="market_news")
    news(kstore, "new", "Bank of Baroda Q2 net profit up 20%", "BANKBARODA", ago(1.5),
         url="https://example.test/other-feed")
    news(kstore, "url", "BoB profit rises", "BANKBARODA", ago(1.0),
         url="https://moneycontrol.com/news/bob-q2.html/")             # same article, tracking parts removed
    news(kstore, "week", "Bank of Baroda Q2 net profit up 20%", "BANKBARODA", ago(9.0),
         url="https://example.test/a-week-earlier")                    # same words 9 days apart: another story
    out = store.search_knowledge("Bank of Baroda profit", symbol="BANKBARODA", limit=10)
    keys = sorted(r["documentId"] for r in out["results"])
    assert len(keys) == 2 and "news:week" in keys                     # old code: 4 results, the same story 3 times
    found = library.find_documents(store.search_knowledge, "BANKBARODA", NOW, 5)
    assert len(found) == 2


# ---- 3c. the age limit ----

def test_old_stories_are_left_out_unless_the_question_asks_for_history(kstore):
    news(kstore, "fresh", "Infosys signs SIMULATED deal", "INFY", ago(3))
    news(kstore, "stale", "Infosys buyback SIMULATED", "INFY", ago(library.LIBRARY_MAX_AGE_DAYS + 5))
    now_only = [d["title"] for d in library.find_documents(store.search_knowledge, "INFY", NOW, 5)]
    assert now_only == ["Infosys signs SIMULATED deal"]
    both = library.find_documents(store.search_knowledge, "INFY", NOW, 5, history=True)
    assert len(both) == 2
    assert library.asks_for_history("What happened to Infosys last year?")
    assert library.asks_for_history("Infosys history of buybacks")
    assert not library.asks_for_history("Why is Infosys down today?")
    rows, sources, facts = library.retrieve({"focus": {"symbol": "TCS"}}, store.search_knowledge, NOW)
    assert facts["reason"] == f"no library document about TCS from the last {library.LIBRARY_MAX_AGE_DAYS} days"


# ---- 3d. one name for news ----

def test_news_is_written_and_returned_under_one_name(kstore):
    news(kstore, "m", "SIMULATED Wipro wins contract", "WIPRO", ago(1), source_type="market_news")
    with store._connect_db() as conn:
        assert conn.execute("SELECT source_type FROM rag_documents").fetchall() == [("news",)]
    with pytest.MonkeyPatch.context() as legacy:   # a row stored under the old name before T-2493
        legacy.setattr(store, "SOURCE_TYPE_ALIASES", {})
        news(kstore, "legacy", "SIMULATED Wipro legacy copy", "WIPRO", ago(2), source_type="market_news")
    with store._connect_db() as conn:
        assert sorted(r[0] for r in conn.execute("SELECT source_type FROM rag_documents")) == ["market_news", "news"]
    for asked in ("news", "market_news"):
        out = store.search_knowledge("Wipro", source_type=asked)
        assert {r["sourceType"] for r in out["results"]} == {"news"} and out["count"] == 2
    assert {d["sourceType"] for d in store.list_documents(source_type="news")["items"]} == {"news"}


# ---- 4. the retired NIFTY engine's records ----

def test_the_retired_engines_records_are_kept_but_never_searched_unless_named(kstore):
    news(kstore, "n", "Nifty closes higher", "NIFTY50", ago(1))
    for kind in sorted(store.RETIRED_SOURCE_TYPES):
        news(kstore, kind, "orchestrator decision NIFTY CONTEXT", "NIFTY", ago(1), source_type=kind,
             body=json.dumps({"instrument": "NIFTY", "decision": "CONTEXT"}))
    plain = store.search_knowledge("NIFTY")
    assert {r["sourceType"] for r in plain["results"]} == {"news"}       # old code: decisions and reports too
    assert store.search_knowledge("NIFTY", as_of=NOW.isoformat())["count"] == 1
    audit = store.search_knowledge("NIFTY", source_type="orchestrator_decision")
    assert [r["sourceType"] for r in audit["results"]] == ["orchestrator_decision"]   # kept, for an audit
    assert not library.library_item({"sourceType": "orchestrator_decision", "publishedAt": ago(1)}, NOW)

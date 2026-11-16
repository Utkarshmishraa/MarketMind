"""T-3747: fact extraction over the STORED news stream of the watch names. Fails on the old code: no job read the news
store for the watch names (fundamentals.job read only the four config companies' filings and IR pages, none set)."""
from __future__ import annotations

from datetime import UTC, datetime

import httpx
import pytest

from fundamentals import news_stream as ns
from fundamentals.store import Store

NOW = datetime(2026, 11, 16, 14, 0, tzinfo=UTC)   # 19:30 IST, after the close
CFG = {"enabled": True, "ai_extract": True, "ai_timeout_seconds": 5, "companies": [{"nse_symbol": "BEL"}],
       "news_stream": {"enabled": True, "days": 3, "max_names": 5, "max_stories_per_name": 2, "page_limit": 60}}


def story(url, main, mentions=(), title="Order win", at="2026-11-16T10:00:00+05:30"):
    return {"url": url, "symbols": list(main), "mentions": list(mentions), "title": title, "summary": f"orders worth Rs 569 crore ({url})",
            "publisher": "SIMULATED Wire", "published_at": at, "topic": None}


NEWS = {"HAL": [story("https://x.test/hal-1", ["HAL"]), story("https://x.test/bel-mention", ["BEL"], ["HAL"]),
                story("https://x.test/hal-2", ["HAL"], at="2026-11-15T10:00:00+05:30"),
                story("https://x.test/hal-3", ["HAL"], at="2026-11-14T10:00:00+05:30")],
        "BEL": []}


def reader(watch=("HAL",), fail=False):
    asked = []

    def read(path, params):
        asked.append((path, dict(params)))
        if path == "/v1/news/briefings/watch":
            if fail:
                raise httpx.ConnectError("ai is off")
            return {"symbols": list(watch)}
        return {"items": NEWS.get(params["about"], [])}
    return read, asked


def record():
    return {"state": "ACCEPTED", "method": "LLM", "evidence": [{"quote": "orders worth Rs 569 crore"}],
            "record": {"kind": "ORDER", "order": {"order_value": 569.0, "currency": "INR", "unit": "CRORE",
                                                  "customer": None, "status": "CONFIRMED_AWARD", "kind": "WIN"}}}


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "f.sqlite3")


def test_watch_names_are_ai_watch_list_then_config_companies():
    read, _ = reader(("HAL", "bel"))
    assert ns.watch_names(CFG, read) == ["HAL", "BEL"]
    read, _ = reader(fail=True)
    assert ns.watch_names(CFG, read) == ["BEL"]      # ai off: the config companies still run


def test_only_main_subject_stories_newest_first():
    got = ns.main_subject_stories({"items": NEWS["HAL"]}, "HAL")
    assert [s["url"] for s in got] == ["https://x.test/hal-1", "https://x.test/hal-2", "https://x.test/hal-3"]


def test_new_stories_are_stored_with_provenance_and_extracted_once(store):
    read, asked = reader()
    sent = []
    out = ns.run(CFG, store, now=NOW, read=read, extractor=lambda body: sent.append(body) or record())
    assert (out.names, out.stories, out.new_documents, out.extracted, out.order_events) == (2, 2, 2, 2, 2)
    assert [b["url"] for b in sent] == ["https://x.test/hal-1", "https://x.test/hal-2"]
    assert sent[0]["text"].startswith("Order win") and sent[0]["symbol"] == "HAL"
    doc = store.find_document(url="https://x.test/hal-1")
    assert doc["source_id"] == ns.SOURCE_ID and doc["publisher"] == "SIMULATED Wire"
    assert ("/v1/news", {"about": "HAL", "window_hours": 72, "limit": 60}) in asked
    again = ns.run(CFG, store, now=NOW, read=read, extractor=lambda body: pytest.fail("extracted twice"))
    assert again.new_documents == 0 and again.already == 2


def test_ai_off_leaves_documents_pending(store):
    read, _ = reader()

    def down(_body):
        raise httpx.ConnectError("ai is off")
    out = ns.run(CFG, store, now=NOW, read=read, extractor=down)
    assert out.new_documents == 2 and out.extraction_failed == 2 and out.extracted == 0
    assert {d["url"] for d in store.documents("PENDING")} == {"https://x.test/hal-1", "https://x.test/hal-2"}


def test_c5_a_failed_extraction_is_retried_from_the_stored_text_and_runs_are_capped(store):
    read, _ = reader()

    def down(_body):
        raise httpx.ConnectError("ai is off")
    ns.run(CFG, store, now=NOW, read=read, extractor=down)
    sent = []
    again = ns.run(CFG, store, now=NOW, read=read, extractor=lambda body: sent.append(body["url"]) or record())
    assert again.new_documents == 0 and sorted(sent) == ["https://x.test/hal-1", "https://x.test/hal-2"]
    assert store.documents("PENDING") == []
    capped = {**CFG, "news_stream": {**CFG["news_stream"], "max_extractions_per_run": 1}}
    fresh = Store(store.path.parent / "g.sqlite3") if hasattr(store, "path") else store
    calls = []
    ns.run(capped, fresh, now=NOW, read=read, extractor=lambda body: calls.append(1) or record())
    assert len(calls) == 1


def test_c5_the_filing_refresh_never_fetches_a_stored_news_document(store, monkeypatch):
    from fundamentals import job
    read, _ = reader()

    def down(_body):
        raise httpx.ConnectError("ai is off")
    ns.run(CFG, store, now=NOW, read=read, extractor=down)    # two news_stream documents left PENDING
    fetched = []
    monkeypatch.setattr(job.intake, "reread", lambda fetcher, doc: fetched.append(doc["url"]) or None)
    cfg = {**CFG, "companies": [{"nse_symbol": "HAL", "name": "HAL"}], "sources": {}}
    job.refresh(cfg, store, now=NOW, extractor=lambda body: record(), list_ai=lambda s, d: [])
    assert fetched == []
"""T-1158 / T-1159: AIAD owns news. Contract, capability auth, stale / duplicate / unavailable, the one writer."""
import json
import sqlite3
from datetime import UTC, datetime, timedelta
from email.utils import format_datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from aiad.api.app import create_app
from aiad.news import contracts, job, sources, store
from aiad.news.contracts import NewsPage, dedup_key
from aiad.security.clients import create_client
from aiad.storage.db import connect, migrate

FIXTURE = Path(__file__).parent / "fixtures" / "news" / "page_v1.json"
FEEDS = [
    {"id": "et-markets", "name": "Economic Times Markets", "url": "https://example.invalid/et", "region": "IN"},
    {"id": "mc-markets", "name": "Moneycontrol Markets", "url": "https://example.invalid/mc", "region": "IN"},
]
RELIANCE = "Reliance Industries shares rise after quarterly results beat estimates"


def rss(*items: tuple[str, str, datetime]) -> bytes:
    body = "".join(f"<item><title>{t}</title><link>{link}</link><description>{t} (report)</description>"
                   f"<pubDate>{format_datetime(at)}</pubDate></item>" for t, link, at in items)
    return f'<?xml version="1.0"?><rss><channel>{body}</channel></rss>'.encode()


@pytest.fixture
def news_env(tmp_path, monkeypatch):
    monkeypatch.setenv("AIAD_NEWS_DB", str(tmp_path / "news.sqlite3"))
    monkeypatch.setenv("AIAD_KNOWLEDGE_DB", str(tmp_path / "knowledge.sqlite3"))
    monkeypatch.delenv("MARKETMIND_NEWS_WRITER", raising=False)
    monkeypatch.setattr(sources, "build_sources", lambda: list(FEEDS))
    monkeypatch.setattr(job, "_rotation", job.collector.Rotation(active=2))
    now = datetime.now(UTC)
    feeds = {
        "et-markets": rss((RELIANCE, "https://et.example/reliance?utm_source=rss", now - timedelta(hours=1)),
                          ("RBI keeps repo rate unchanged in policy review", "https://et.example/rbi", now - timedelta(hours=2)),
                          ("Old budget preview for infrastructure spending", "https://et.example/old", now - timedelta(days=5))),
        "mc-markets": rss((RELIANCE, "https://mc.example/reliance", now - timedelta(hours=1))),
    }
    return {"feeds": feeds, "fetch": lambda source, _timeout: feeds[source["id"]], "now": now}


@pytest.fixture
def api(tmp_path, news_env):
    db = tmp_path / "svc.sqlite3"
    c = connect(db)
    migrate(c)
    tokens = {"all": create_client(c, "mia"), "search_only": create_client(c, "narrow", capabilities=["knowledge/search"]),
              "news_only": create_client(c, "reader", capabilities=["news/read"])}
    c.close()
    return TestClient(create_app("ui-session-token", db_path=db), base_url="http://127.0.0.1:8766"), tokens


def auth(token):
    return {"Authorization": f"Bearer {token}"}


def rows(table="news_items"):
    conn = store.connect()
    try:
        return conn.execute(f"SELECT COUNT(1) FROM {table}").fetchone()[0]
    finally:
        conn.close()


# ---- contract (T-1158) ----

def test_fixture_page_is_the_v1_contract_and_the_endpoint_answers_the_same_shape(api, news_env):
    fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
    NewsPage.model_validate(fixture)                       # the shared fixture MIA's adapter test also reads
    assert job.run_once(fetch=news_env["fetch"])["status"] == "OK"
    client, tokens = api
    body = client.get("/v1/news", params={"region": "IN", "limit": 5}, headers=auth(tokens["all"])).json()
    assert body["schema_version"] == "aiad.news.v1" and body["status"] == "OK" and body["writer"] == "aiad"
    assert set(body) == set(fixture) and set(body["page"]) == set(fixture["page"])
    item = body["items"][0]
    assert set(item) == set(fixture["items"][0]) and set(item["provenance"]) == set(fixture["items"][0]["provenance"])
    for story in body["items"]:   # provenance a citation needs is explicit on every story
        assert len(story["dedup_key"]) == 32 and story["source_id"] in {"et-markets", "mc-markets"}
        assert story["url"].startswith("https://") and story["ingested_at"] and story["provenance"]["verified"] is False
        assert story["provenance"]["kind"] == "REPORTED_INFORMATION"
        assert not {"signal", "confidence", "recommendation"} & set(story)   # news is information, never a signal


def test_one_dedup_key_ignores_tracking_and_fragments_and_falls_back_to_title():
    assert dedup_key("https://ET.example/a/?utm_source=x#top", "T") == dedup_key("https://et.example/a", "other title")
    assert dedup_key(None, "Same  Title", "Pub") == dedup_key("", "same title", "pub")
    assert dedup_key("https://et.example/a", "T") != dedup_key("https://et.example/b", "T")


def test_pagination_offset_limit_and_next_offset(api, news_env):
    job.run_once(fetch=news_env["fetch"])
    client, tokens = api
    first = client.get("/v1/news", params={"region": "IN", "limit": 1}, headers=auth(tokens["all"])).json()
    assert first["total"] == 2 and first["page"] == {"offset": 0, "limit": 1, "returned": 1, "hasMore": True, "nextOffset": 1}
    second = client.get("/v1/news", params={"region": "IN", "offset": 1, "limit": 1}, headers=auth(tokens["all"])).json()
    assert second["page"]["nextOffset"] is None and second["items"][0]["dedup_key"] != first["items"][0]["dedup_key"]
    capped = client.get("/v1/news", params={"limit": 500}, headers=auth(tokens["all"])).json()
    assert capped["page"]["limit"] == contracts.MAX_PAGE


# ---- capability auth ----

def test_unauthorized_clients_cannot_read_news(api):
    client, tokens = api
    assert client.get("/v1/news").status_code == 401
    assert client.get("/v1/news", headers=auth("aiad_wrong")).status_code == 401
    assert client.get("/v1/news", headers={"X-AIAD-Token": "ui-session-token"}).status_code == 401  # browser session: no
    refused = client.get("/v1/news", headers=auth(tokens["search_only"]))
    assert refused.status_code == 403 and "news/read" in refused.json()["detail"]
    assert client.get("/v1/news", headers=auth(tokens["news_only"])).status_code == 200
    assert client.get("/v1/news", headers={**auth(tokens["all"]), "Origin": "http://evil.example"}).status_code == 403


# ---- stale / duplicate / unavailable ----

def test_stale_items_stay_out_of_the_current_window_and_an_old_run_reads_stale(api, news_env):
    job.run_once(fetch=news_env["fetch"])
    client, tokens = api
    titles = [s["title"] for s in client.get("/v1/news", params={"region": "ALL"}, headers=auth(tokens["all"])).json()["items"]]
    assert "Old budget preview for infrastructure spending" not in titles and RELIANCE in titles
    week = client.get("/v1/news", params={"region": "ALL", "window_hours": 168}, headers=auth(tokens["all"])).json()
    assert "Old budget preview for infrastructure spending" in [s["title"] for s in week["items"]]
    conn = store.connect()
    try:
        later = store.page(conn, region="ALL", now=datetime.now(UTC) + timedelta(hours=2))
    finally:
        conn.close()
    assert later["status"] == "STALE" and later["items"] and "45 minutes" in later["reason"]


def test_duplicates_collapse_within_a_run_and_across_restarts(news_env, monkeypatch):
    first = job.run_once(fetch=news_env["fetch"])
    assert first["new"] == 3 and rows() == 3                     # Reliance from two feeds is ONE story
    conn = store.connect()
    try:
        reliance = [json.loads(r[0]) for r in conn.execute("SELECT payload_json FROM news_items")
                    if RELIANCE in json.loads(r[0])["title"]][0]
    finally:
        conn.close()
    assert reliance["provenance"]["source_count"] == 2
    assert set(reliance["provenance"]["feed_ids"]) == {"et-markets", "mc-markets"}
    # a restarted process: other feed first (so another report becomes the representative), same stories
    monkeypatch.setattr(sources, "build_sources", lambda: list(reversed(FEEDS)))
    monkeypatch.setattr(job, "_rotation", job.collector.Rotation(active=2))
    again = job.run_once(fetch=news_env["fetch"])
    assert again["new"] == 0 and rows() == 3 and again["indexed"] == 0
    conn = store.connect()
    try:
        after = store.get(conn, reliance["dedup_key"])
        indexed = conn.execute("SELECT COUNT(1) FROM news_items WHERE rag_indexed = 1").fetchone()[0]
    finally:
        conn.close()
    assert after["ingested_at"] == reliance["ingested_at"] and after["provenance"]["source_count"] == 2
    assert indexed == 3   # each story went into RAG once, with its dedup key and feed id for citations
    from aiad.knowledge import store as knowledge
    docs = knowledge.list_documents(limit=20, source_type="news")["items"]
    assert len(docs) == 3 and reliance["dedup_key"] in {d["sourceKey"] for d in docs}
    assert all(d["metadata"]["source_id"] in {"et-markets", "mc-markets"} and d["metadata"]["dedup_key"] == d["sourceKey"]
               for d in docs)


def test_unavailable_when_nothing_was_ingested_or_the_store_cannot_be_read(api, monkeypatch):
    client, tokens = api
    empty = client.get("/v1/news", headers=auth(tokens["all"])).json()
    assert empty["status"] == "UNAVAILABLE" and empty["items"] == [] and empty["reason"]

    def broken(*_a, **_k):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(store, "connect", broken)
    body = client.get("/v1/news", headers=auth(tokens["all"])).json()
    assert body["status"] == "UNAVAILABLE" and "could not be read" in body["reason"] and body["items"] == []
    NewsPage.model_validate(body)


def test_a_failed_feed_is_recorded_and_the_rest_are_stored(news_env):
    def flaky(source, timeout):
        if source["id"] == "mc-markets":
            raise OSError("connection refused")
        return news_env["fetch"](source, timeout)

    out = job.run_once(fetch=flaky)
    assert out["status"] == "DEGRADED" and out["source_ok"] == 1 and out["errors"][0]["source"] == "Moneycontrol Markets"
    assert rows() == 3


# ---- the one writer (T-1159) ----

def test_the_writer_lease_blocks_a_second_writer_and_expires_after_a_crash(news_env):
    conn = store.connect()
    try:
        now = datetime.now(UTC)
        assert store.acquire_lease(conn, "serve:1", now)
        assert not store.acquire_lease(conn, "cli:2", now)                                    # never two writers
        assert job.run_once(fetch=news_env["fetch"], holder="cli:2")["status"] == "BUSY" and rows() == 0
        assert store.acquire_lease(conn, "cli:2", now + timedelta(seconds=store.LEASE_SECONDS + 1))  # crash recovery
    finally:
        conn.close()


@pytest.mark.parametrize("value, starts", [("", True), ("aiad", True), ("AIAD", True), ("server", False),
                                           (" Server ", False), ("bogus", True)])
def test_aiad_registers_its_news_clock_only_when_it_is_the_writer(monkeypatch, value, starts):
    monkeypatch.setattr(job, "_started", False)
    monkeypatch.setattr(job, "_loop", lambda: None)
    assert job.register_writer({"MARKETMIND_NEWS_WRITER": value}) is starts
    assert job.registered() is starts
    assert job.register_writer({"MARKETMIND_NEWS_WRITER": value}) is False   # never a second clock in one process


def test_serve_registers_the_news_writer_and_the_cli_refuses_when_the_server_writes(monkeypatch):
    from typer.testing import CliRunner

    from aiad.cli import main as cli

    source = Path(cli.__file__).read_text(encoding="utf-8")
    serve = source[source.index("def serve("): source.index("knowledge_app = typer.Typer")]
    assert "news_job.register_writer()" in serve
    monkeypatch.setenv("MARKETMIND_NEWS_WRITER", "server")
    result = CliRunner().invoke(cli.app, ["news", "ingest"])
    assert result.exit_code == 2 and "REFUSED" in result.output

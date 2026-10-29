"""T-2151: AI summaries of stored news stories (aiad.news.summaries, POST /v1/news/summaries). Old code: the store and
contract had no summary and nothing wrote one. MOCKED model answers and a fixed clock; no real model is called."""
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from aiad.api.app import create_app
from aiad.news import contracts, store, summaries
from aiad.news.contracts import NewsPage, dedup_key
from aiad.providers.ollama_provider import ProviderError
from aiad.core.types import FailureType
from aiad.security.clients import create_client
from aiad.storage.db import connect, migrate

NOW = datetime(2026, 10, 29, 10, 45, tzinfo=UTC)   # 16:15 IST, the after-close chain


def story(n: int, hours_ago: float) -> tuple[dict, list[str]]:
    title = f"Story number {n} about the Indian market"
    key = dedup_key(f"https://example.invalid/{n}", title)
    return ({"dedup_key": key, "source_id": "et-markets", "url": f"https://example.invalid/{n}", "title": title,
             "publisher": "Economic Times", "published_at": (NOW - timedelta(hours=hours_ago)).isoformat(),
             "ingested_at": NOW.isoformat(), "last_seen_at": NOW.isoformat(), "region": "IN",
             "summary": f"Source text of story {n}.",
             "provenance": {"sources": ["Economic Times"], "display_sources": ["Economic Times"], "source_count": 1}},
            [key])


@pytest.fixture
def news(tmp_path, monkeypatch):
    monkeypatch.setenv("AIAD_NEWS_DB", str(tmp_path / "news.sqlite3"))
    conn = store.connect()
    keys = store.upsert(conn, [story(1, 1), story(2, 2), story(3, 3)], NOW)
    yield conn, keys
    conn.close()


def test_a_run_summarises_only_unsummarised_stories_labelled_with_provider_and_model(news):
    conn, keys = news
    store.save_summary(conn, keys[0], "Already summarised.", provider="local", model="qwen3:8b", now=NOW)
    prompts = []

    def runner(prompt):
        prompts.append(prompt)
        return "qwen3:8b", "A short summary.", None
    out = summaries.run_once(conn, runner, now=NOW)
    assert out["status"] == "OK" and out["pending"] == 2 and out["summarised"] == 2
    assert len(prompts) == 2 and not any("story number 1 " in p.lower() for p in prompts)
    assert all("Source text of story" in p for p in prompts)       # grounded in the story's own text
    assert summaries.run_once(conn, runner, now=NOW)["pending"] == 0   # a second run finds nothing new
    got = store.get(conn, keys[1])["ai_summary"]
    assert got == {"text": "A short summary.", "provider": "local", "model": "qwen3:8b", "created_at": NOW.isoformat()}
    assert store.get(conn, keys[0])["ai_summary"]["text"] == "Already summarised."


def test_a_provider_failure_leaves_stories_unsummarised_and_never_raises(news):
    conn, keys = news

    def down(_prompt):
        raise ProviderError(FailureType.ENVIRONMENT_FAILURE, "Ollama is not reachable")
    out = summaries.run_once(conn, down, now=NOW)
    assert out["status"] == "FAILED" and out["summarised"] == 0 and "Ollama is not reachable" in out["reason"]
    assert all(store.get(conn, k)["ai_summary"] is None for k in keys)
    assert len(store.unsummarised(conn)) == 3

    answers = iter([("qwen3:8b", "", None), ("qwen3:8b", "Second.", None), ("qwen3:8b", None, "truncated")])
    out = summaries.run_once(conn, lambda _p: next(answers), now=NOW)
    assert out["status"] == "PARTIAL" and out["summarised"] == 1 and out["failed"] == 2
    assert len(store.unsummarised(conn)) == 2


def test_the_page_carries_the_summary_or_none_in_the_contract(news):
    conn, keys = news
    store.save_summary(conn, keys[0], "Summary one.", provider="local", model="qwen3:8b", now=NOW)
    body = store.page(conn, now=NOW)
    page = NewsPage.model_validate({**body, "writer": "aiad"}).model_dump(mode="json")
    by_key = {i["dedup_key"]: i for i in page["items"]}
    assert by_key[keys[0]]["ai_summary"]["provider"] == "local"
    assert by_key[keys[1]]["ai_summary"] is None and by_key[keys[2]]["ai_summary"] is None
    with pytest.raises(ValueError):
        contracts.AiSummary.model_validate({"text": "x", "provider": "local", "model": "m", "created_at": "t", "go": 1})


def test_the_route_runs_one_summary_pass_for_the_jobs_client(news, tmp_path, monkeypatch):
    conn, keys = news
    db = tmp_path / "svc.sqlite3"
    c = connect(db)
    migrate(c)
    jobs, reader = create_client(c, "mia"), create_client(c, "reader", capabilities=["news/read"])
    c.close()
    monkeypatch.setattr(summaries, "local_runner", lambda _obs: (lambda _p: ("qwen3:8b", "Mocked summary.", None)))
    client = TestClient(create_app("ui-session-token", db_path=db), base_url="http://127.0.0.1:8766")
    assert client.post("/v1/news/summaries", headers={"Authorization": f"Bearer {reader}"}).status_code == 403
    r = client.post("/v1/news/summaries", headers={"Authorization": f"Bearer {jobs}"})
    assert r.status_code == 200 and r.json()["summarised"] == 3 and r.json()["provider"] == "local"
    item = client.get(f"/v1/news/items/{keys[2]}", headers={"Authorization": f"Bearer {reader}"}).json()
    assert item["ai_summary"]["text"] == "Mocked summary." and item["ai_summary"]["model"] == "qwen3:8b"

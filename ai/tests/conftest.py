"""Shared test isolation for ai.

`ai-router serve` starts the news clock (T-1159), a daemon thread that fetches live feeds and writes stories into the
knowledge store named by AIAD_KNOWLEDGE_DB at that moment. A test that calls `cli.serve` (test_service_restart) would
leave that thread running, and it wrote real news into whatever store a later test pointed the variable at (the
retriever evaluation found a key it never ingested, 22 Oct gate). No test may run the real clock: the loop is a no-op
here; tests of the clock itself call run_once with a fake fetch.
"""
import threading

import pytest


@pytest.fixture(autouse=True)
def _no_live_news_clock(monkeypatch):
    from aiad.news import job

    monkeypatch.setattr(job, "_loop", lambda: None)


@pytest.fixture(autouse=True)
def _no_live_briefing_worker(monkeypatch):
    """T-3109: no test starts the briefing worker (it would ask Ollama); a test runs a queued task by hand."""
    from aiad.news import briefing

    monkeypatch.setattr(briefing, "_work", lambda: None)


# Background threads that read the knowledge store named by AIAD_KNOWLEDGE_DB at the time they run: the job queue's
# worker (a pullback read looks up stored news) and operations_summary.CachedView's refresh (knowledge, GPU, Ollama).
BACKGROUND_READERS = {"aiad-job", "aiad-summary-refresh"}


@pytest.fixture(autouse=True)
def _own_knowledge_store(monkeypatch, tmp_path_factory):
    """T-2143: desk answers now search the knowledge library; a test that does not name a store gets its own empty one,
    never the machine's data folder (a test's own AIAD_KNOWLEDGE_DB setting still wins: it runs after this one).

    T-4135: the store lives in its own folder, never in the test's tmp_path, so it can never show up among the files a
    test writes there (the LoRA export lists its folder). And no background reader outlives its test: an API test
    returns while its queued job (or status refresh) still runs, and under the gate's load that thread opened the
    NEXT test's store, which then sat in that test's tmp_path; teardown joins every such thread this test started,
    while its own store is still the one named."""
    before = set(threading.enumerate())
    monkeypatch.setenv("AIAD_KNOWLEDGE_DB", str(tmp_path_factory.mktemp("knowledge") / "knowledge-own.sqlite3"))
    yield
    for t in threading.enumerate():
        if t.name in BACKGROUND_READERS and t not in before:
            t.join(60)
            assert not t.is_alive(), f"background thread {t.name} started by this test was still running 60 s after it"


@pytest.fixture(autouse=True)
def _own_news_universe(monkeypatch, tmp_path):
    """T-2775: the tagger reads the traded-universe file from the data folder; a test gets none (the static list) and
    never asks market-data for one, unless it sets its own (a test's own setting runs after this one)."""
    monkeypatch.setenv("AIAD_NEWS_UNIVERSE_FILE", str(tmp_path / "news-universe-none.json"))
    monkeypatch.delenv("AIAD_MARKET_DATA_URL", raising=False)
    from aiad.news import universe
    monkeypatch.setattr(universe, "_last_failure", {})   # T-3837: a failed rebuild of one test never labels another's page

"""Shared test isolation for AIAD.

`ai-router serve` starts the news clock (T-1159), a daemon thread that fetches live feeds and writes stories into the
knowledge store named by AIAD_KNOWLEDGE_DB at that moment. A test that calls `cli.serve` (test_service_restart) would
leave that thread running, and it wrote real news into whatever store a later test pointed the variable at (the
retriever evaluation found a key it never ingested, 22 Oct gate). No test may run the real clock: the loop is a no-op
here; tests of the clock itself call run_once with a fake fetch.
"""
import pytest


@pytest.fixture(autouse=True)
def _no_live_news_clock(monkeypatch):
    from aiad.news import job

    monkeypatch.setattr(job, "_loop", lambda: None)


@pytest.fixture(autouse=True)
def _own_knowledge_store(monkeypatch, tmp_path):
    """T-2143: desk answers now search the knowledge library; a test that does not name a store gets its own empty one,
    never the machine's data folder (a test's own AIAD_KNOWLEDGE_DB setting still wins: it runs after this one)."""
    monkeypatch.setenv("AIAD_KNOWLEDGE_DB", str(tmp_path / "knowledge-own.sqlite3"))

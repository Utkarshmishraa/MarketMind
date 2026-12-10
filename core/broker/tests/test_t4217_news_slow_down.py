"""T-4217 (live 19 Nov 2026, 16:05-16:22): ai answered HTTP 429 ("rate limit exceeded; slow down") to the broker's reads and
News printed "No configured news sources responded". A 429 is ai's budget per calling service: the page says so in
words, keeps the last page ai gave (the old store has been empty since its writer was deleted) and does not ask again
inside ai's Retry-After. Simulated answers in ai's real shape."""
import json

from src.services import news_reader
from tests.test_t1159_news_ai_adapter import (  # noqa: F401 - the fixtures and helpers of the adapter's tests
    FIXTURE, FakeResponse, _aiad_not_marked_down, aiad_answers, stored)


class SlowDownResponse(FakeResponse):
    headers = {"Retry-After": "7"}

    def __init__(self):
        super().__init__(429, {"detail": "rate limit exceeded; slow down"})


def test_a_429_with_nothing_held_says_slow_down_and_serves_the_stored_headlines(monkeypatch, stored):
    aiad_answers(monkeypatch, SlowDownResponse())
    body = news_reader.list_news("IN", False, True, 1, 0, 18, False)
    assert [i["id"] for i in body["items"]] == ["raw-old-1"]
    assert body["freshness"]["status"] == "STALE" and body["freshness"]["source"] == "server-store"
    assert body["freshness"]["reason"] == "the news service asked us to slow down: showing stored headlines (read-only)"
    assert "HTTP" not in body["freshness"]["reason"]


def test_a_429_after_a_good_page_serves_that_page_labelled_and_waits_for_retry_after(monkeypatch, stored):
    page = json.loads(FIXTURE.read_text(encoding="utf-8"))
    aiad_answers(monkeypatch, FakeResponse(200, page))
    good = news_reader.list_news("IN", False, True, 1, 0, 18, False)
    assert good["freshness"]["source"] == "aiad" and good["items"]
    monkeypatch.setattr(news_reader._PAGES, "stale", 900.0)   # in session (off-market the window has no limit)
    for entry in news_reader._PAGES._entries.values():
        entry.at -= 10 ** 6   # older than any stale window: the next read must load
    calls = aiad_answers(monkeypatch, SlowDownResponse())
    body = news_reader.list_news("IN", False, True, 1, 0, 18, False)
    assert [i["id"] for i in body["items"]] == [i["id"] for i in good["items"]]   # not the old store's one headline
    assert body["freshness"]["status"] == "STALE" and body["freshness"]["source"] == "aiad"
    assert body["freshness"]["reason"].startswith("the news service asked us to slow down: showing the last headlines")
    news_reader.list_news("IN", False, True, 1, 0, 18, False)
    assert len(calls) == 1   # ai is not asked again inside its Retry-After

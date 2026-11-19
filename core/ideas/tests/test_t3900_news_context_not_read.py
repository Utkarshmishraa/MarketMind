"""T-3900 (end-to-end check 17 Nov 2026: 'Alert news context fetch failed: ReadTimeout' at 10:00:55, and the alert went
out with nothing saying its news was not read): an alert built while the AI news read times out carries the status
'unavailable', and its line says the news was not read and when it was tried; the Ideas chip keeps its short words.
Root cause: the failed read was stored as NEWS_UNAVAILABLE with its time, but the words served ('News not available')
dropped the time and did not say the read had failed. Fixed instants, SIMULATED contracts and quotes, a real ideas
store; the AI read is a fake that times out (no network)."""
from __future__ import annotations

import asyncio

from ideas import desk_view
from ideas.alerts import news_context
from ideas.tests.test_t3611_alert_news_context import (  # noqa: F401 - store and _setup are fixtures
    EVENT_WINDOW, IDEA, _read, _ready, _run, _setup, answer, at, store)


def test_an_alert_built_while_the_news_read_times_out_says_news_not_read_with_its_time(store, monkeypatch):
    aid = _ready(store)

    async def times_out(params):
        raise asyncio.TimeoutError()
    monkeypatch.setattr(news_context, "_get", times_out)
    counts = _run(store, news_context.fetch, at("10:02:30"), 0.0)       # the real reader over the timing-out read
    assert counts["unavailable"] == 1
    news = _read(store, aid)["news"]
    assert news["status"] == "unavailable" and news["label"] == "NEWS_UNAVAILABLE"   # old: no status field
    assert news["tried_at"] == at("10:02:30").isoformat()
    assert news["text"] == "News not available (news not read at 10:02 IST; asked again every 5 min)"   # old: no time
    row = desk_view.lifecycle_row({"idea_id": IDEA, "label": "SBIN 800 CE", "state": "READY", "status": "Ready",
                                   "words": "Ready", "news_context": news})
    assert [c["text"] for c in row["chips"]][-1] == "News not available"   # the chip keeps its short words
    assert "news not read at 10:02 IST" in row["news"]["text"]             # the row's line has the time


def test_the_answer_that_comes_later_replaces_the_not_read_words(store):
    aid = _ready(store)
    _run(store, lambda *a: None, at("10:02:30"), 0.0)
    _run(store, lambda *a: answer(["NO_RELEVANT_NEWS"]), at("10:08:00"), 400.0)
    news = _read(store, aid)["news"]
    assert (news["status"], news["tried_at"], news["text"]) == ("read", None, "No linked news")


def test_pending_and_no_ai_service_are_told_apart():
    assert news_context.view([], {})["status"] == "pending"
    off = news_context.view([], {}, ai_set_up=False)
    assert off["status"] == "unavailable"
    assert off["text"] == "News not available (news not read: no AI service is set up on this machine)"
    risk = news_context.view([{"phase": "AT_SEND", "read_for": "x", "read_at": at("10:02:30").isoformat(),
                               "label": "NEWS_UNAVAILABLE", "labels": ["NEWS_UNAVAILABLE"], "store_status": "UNAVAILABLE",
                               "words": "", "context": {}}], {"event_window": EVENT_WINDOW})
    assert risk["labels"] == ["HIGH_EVENT_RISK", "NEWS_UNAVAILABLE"] and risk["status"] == "unavailable"
    assert risk["text"].endswith("(news not read at 10:02 IST; asked again every 5 min)") and "RBI MPC" in risk["text"]

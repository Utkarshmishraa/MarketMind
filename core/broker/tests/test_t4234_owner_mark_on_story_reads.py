"""T-4234: the owner mark of the web front door reaches ai on the briefing and event reads too (ai leaves an owner-only
source's story, BSE, to the owner). Without the mark nothing is sent, so a viewer's read keeps its public answer."""
import httpx

from src.services import ai_gateway, news_briefing, news_reader


def _capture(monkeypatch):
    seen = []

    def request(method, path, *, timeout=10.0, params=None, **kw):
        seen.append((path, dict(params or {})))
        return httpx.Response(404, request=httpx.Request(method, "http://ai" + path))
    monkeypatch.setattr(ai_gateway, "configured", lambda: True)
    monkeypatch.setattr(ai_gateway, "request", request)
    return seen


def test_the_event_read_sends_the_owner_mark_only_for_the_owner(monkeypatch):
    seen = _capture(monkeypatch)
    news_reader.get_event("ev_" + "a" * 24)
    news_reader.get_event("ev_" + "a" * 24, owner=True)
    assert [p for _, p in seen] == [{}, {"owner": "true"}]


def test_the_briefing_read_sends_the_owner_mark_only_for_the_owner(monkeypatch):
    seen = _capture(monkeypatch)
    news_briefing.get_briefing("b" * 32)
    news_briefing.get_briefing("b" * 32, owner=True)
    assert [p for _, p in seen] == [{}, {"owner": "true"}]

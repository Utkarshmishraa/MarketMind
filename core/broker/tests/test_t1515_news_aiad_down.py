"""T-1515 (owner 23 Oct 2026 22:45: "response time of each page is too slow"): /news took 3.9-4.0 s on every read.

Root cause (live, 23 Oct 22:45): the AIAD container was stopped, so its compose name no longer resolved, and the name
lookup inside the server container took ~4 s on every call (httpx's timeout does not bound DNS). Now the AIAD call
waits at most its deadline, and after a miss AIAD is not asked again for AIAD_RETRY_SECONDS: the stored headlines are
served at once, labelled STALE with the same reason. Every headline here is SIMULATED; no network."""
import time

import httpx

from src.services import ai_gateway, news_reader
from tests.test_t1159_news_aiad_adapter import _aiad_not_marked_down, aiad_answers, stored  # noqa: F401 (fixtures)
import pytest

pytestmark = pytest.mark.timing   # T-1709: asserts wall-clock time; the release gate runs it in the serial phase


def test_a_slow_name_lookup_is_cut_at_the_deadline_and_not_repeated(monkeypatch, stored):
    """Old code: every read waited the full lookup (here 3 s), however short the configured timeout."""
    monkeypatch.setenv("NEWS_AIAD_TIMEOUT_SECONDS", "0.5")
    calls = []

    def slow_dns(method, path, *, timeout=10.0, **kw):
        calls.append(path)
        time.sleep(3.0)
        raise httpx.ConnectError("[Errno -2] Name or service not known")
    monkeypatch.setattr(ai_gateway, "configured", lambda: True)
    monkeypatch.setattr(ai_gateway, "request", slow_dns)
    t = time.monotonic()
    first = news_reader.list_news("IN", False, True, 1, 0, 18, False)
    took = time.monotonic() - t
    assert took < 2.0, f"the first read waited {took:.1f} s for AI service (deadline 0.5 s)"
    assert first["freshness"]["status"] == "STALE"
    assert "AI service did not answer (TimeoutError)" in first["freshness"]["reason"]
    t = time.monotonic()
    second = news_reader.list_news("IN", False, True, 1, 0, 18, False)
    assert time.monotonic() - t < 0.5 and len(calls) == 1, "AI service was asked again inside the retry window"
    assert second["freshness"]["reason"] == first["freshness"]["reason"]
    assert [i["id"] for i in second["items"]] == ["raw-old-1"]


def test_aiad_is_asked_again_after_the_retry_window(monkeypatch, stored):
    calls = aiad_answers(monkeypatch, httpx.ConnectError("refused"))
    news_reader.list_news("IN", False, True, 1, 0, 18, False)
    news_reader.list_news("IN", False, True, 1, 0, 18, False)
    assert len(calls) == 1
    news_reader._DOWN["until"] = time.monotonic() - 1   # the window has passed
    out = news_reader.list_news("IN", False, True, 1, 0, 18, False)
    assert len(calls) == 2 and out["freshness"]["reason"].startswith("AI is off: start it on System")   # T-1812

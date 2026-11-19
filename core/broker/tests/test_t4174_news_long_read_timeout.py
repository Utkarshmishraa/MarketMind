"""T-4174 (19 Nov 2026 news batch 3): one timed-out 30-day News read marked the AI news service down for EVERY news read
for AIAD_RETRY_SECONDS (60 s), so the default page (ready after every run, answered in milliseconds) served stored
headlines labelled "AI service did not answer". A long window is grouped on its first read (about 3 s): its timeout
says that read is slow, so only long reads wait out the hold. A timeout of the default page still holds every read
(T-1515: a stopped ai container, a name lookup that never answers). Headlines are SIMULATED; no network."""
import httpx
import pytest

from src.services import ai_gateway, news_reader
from tests.test_t1159_news_ai_adapter import _aiad_not_marked_down, stored  # noqa: F401 (fixtures)


@pytest.fixture(autouse=True)
def _slow_long_cleared():
    news_reader._SLOW_LONG.clear()
    yield
    news_reader._SLOW_LONG.clear()


def _answers(monkeypatch, timeout_for_long):
    calls = []

    def request(method, path, *, timeout=10.0, params=None, **kw):
        calls.append(int((params or {}).get("window_hours") or 72))
        if timeout_for_long and calls[-1] > 72:
            raise TimeoutError("AI news read exceeded its deadline")
        raise httpx.ConnectError("refused")   # the default page here fails the same fast way a stopped ai does
    monkeypatch.setattr(ai_gateway, "configured", lambda: True)
    monkeypatch.setattr(ai_gateway, "request", request)
    return calls


def test_a_timed_out_long_read_does_not_hold_the_default_page(monkeypatch, stored):
    calls = _answers(monkeypatch, timeout_for_long=True)
    long_read = news_reader.list_news("IN", False, True, 1, 0, 18, False, window_hours=720)
    assert "did not answer (TimeoutError)" in long_read["freshness"]["reason"]
    assert news_reader._DOWN == {}                                       # old: set for 60 s, for every read
    news_reader.list_news("IN", False, True, 1, 0, 18, False)             # the default page is still asked
    assert calls == [720, 72]
    news_reader.list_news("IN", False, True, 1, 0, 18, False, window_hours=720)   # the long read waits out its own hold
    assert calls == [720, 72]


def test_a_refused_connection_still_holds_every_read(monkeypatch, stored):
    calls = _answers(monkeypatch, timeout_for_long=False)
    news_reader.list_news("IN", False, True, 1, 0, 18, False, window_hours=720)
    news_reader.list_news("IN", False, True, 1, 0, 18, False)
    assert calls == [720] and news_reader._DOWN                          # ai is down: nothing asks it again for a minute

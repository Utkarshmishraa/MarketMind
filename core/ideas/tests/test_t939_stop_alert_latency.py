"""T-939: the stop watch reads one batch live quote of the ACTIVE option ideas' contracts per fast pass and says, per idea,
whether a fresh quote is at or through its stop (CROSSED, sticky while the idea stays ACTIVE), clear, or STALE /
UNAVAILABLE with the reason: a stale or missing quote moves nothing and is reported, never a silent miss. The stop itself
is decided by each idea's own closed bars. Fixed clock and fake option quotes; no network.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

from ideas.ideas import service as service_module
from ideas.ideas import stop_watch as stop_watch_module
from ideas.ideas.pacing import PassTuning

UTC = timezone.utc


def _quote(ltp: float, at: datetime, source: str = "KITE_LIVE", symbol: str = "X26OCT100CE") -> dict:
    return {"tradingsymbol": symbol, "source": source, "timestamp": at.isoformat(),
            "leg": {"tradingsymbol": symbol, "lastPrice": ltp, "bidprice": ltp - 0.05, "askPrice": ltp + 0.05}}


def _watching(book: dict):
    from ideas.ideas.service import IdeasService
    service = IdeasService.__new__(IdeasService)
    service.tuning, service.state, service._stop_crossed = PassTuning(), {}, {}
    service._stop_watch_incidents = stop_watch_module.stop_watch_incidents()   # T-1834: made in __init__, which __new__ skips
    service._stop_watch_clean_since = None   # T-1990: made in __init__ too

    async def quotes(contracts):
        return dict(book)
    service._option_quotes = quotes
    return service


IDEA = {"idea_id": "I1", "symbol": "AAA", "status": "ACTIVE", "family": "STAGED_BREAKOUT", "stop": 10.0,
        "contract": {"tradingsymbol": "AAA26OCT100CE"}}
NOW = datetime(2026, 10, 16, 5, 0, tzinfo=UTC)


def test_stop_alert_latency_a_stale_quote_through_the_stop_moves_nothing():
    """Fail closed: a quote older than the age limit (60 s) is STALE with its age, never CROSSED."""
    service = _watching({"AAA26OCT100CE": (_quote(6.0, NOW - timedelta(seconds=120), symbol="AAA26OCT100CE"), None)})
    assert asyncio.run(service._stop_watch([IDEA], NOW)) == frozenset() and service._stop_crossed == {}
    row = service.state["timeliness"]["stop_watch"]["ideas"][0]
    assert row["state"] == stop_watch_module.STOP_STALE and "120s old" in row["reason"]


def test_stop_alert_latency_a_missing_quote_is_reported_unavailable():
    service = _watching({})
    assert asyncio.run(service._stop_watch([IDEA], NOW)) == frozenset()
    view = service.state["timeliness"]["stop_watch"]
    assert view["ideas"][0]["state"] == stop_watch_module.STOP_UNAVAILABLE and view["ideas"][0]["reason"]
    assert view["counts"][stop_watch_module.STOP_UNAVAILABLE] == view["active"] == 1


def test_stop_alert_latency_a_fresh_quote_through_the_stop_is_crossed():
    service = _watching({"AAA26OCT100CE": (_quote(9.9, NOW - timedelta(seconds=2), symbol="AAA26OCT100CE"), None)})
    assert asyncio.run(service._stop_watch([IDEA], NOW)) == frozenset({"AAA"})
    view = service.state["timeliness"]["stop_watch"]
    assert view["ideas"][0]["state"] == stop_watch_module.STOP_CROSSED and view["counts"][stop_watch_module.STOP_CROSSED] == 1


def test_stop_alert_latency_quote_verdicts():
    now = datetime(2026, 10, 16, 5, 0, tzinfo=UTC)
    fresh = now - timedelta(seconds=5)
    sm = stop_watch_module

    def state(answer) -> str:
        return sm.stop_quote_state(10.0, answer, now, 60)["state"]
    assert state((_quote(9.95, fresh), None)) == sm.STOP_CROSSED
    assert state((_quote(10.0, fresh), None)) == sm.STOP_CROSSED                 # at the stop
    assert state((_quote(10.05, fresh), None)) == sm.STOP_CLEAR
    assert state((_quote(9.0, now - timedelta(seconds=61)), None)) == sm.STOP_STALE
    assert state((_quote(9.0, fresh, source="DEMO"), None)) == sm.STOP_STALE
    assert state(({**_quote(9.0, fresh), "timestamp": "2026-10-16T10:29:55"}, None)) == sm.STOP_STALE   # no zone
    no_ltp = _quote(9.0, fresh)
    no_ltp["leg"]["lastPrice"] = None
    assert state((no_ltp, None)) == sm.STOP_UNAVAILABLE
    missing = sm.stop_quote_state(10.0, (None, "Kite returned no quote for this contract"), now, 60)
    assert missing["state"] == sm.STOP_UNAVAILABLE and missing["reason"] == "Kite returned no quote for this contract"
    assert state(None) == sm.STOP_UNAVAILABLE


def test_stop_alert_latency_a_crossing_stays_first_until_the_idea_closes():
    """Sticky: a quote seen through the stop mid-bar stays CROSSED on the next pass even if the next quote is back
    above (that bar's low is through the stop); it is forgotten once the idea is no longer ACTIVE."""
    now, idea = NOW, IDEA
    book = {"AAA26OCT100CE": (_quote(9.9, now - timedelta(seconds=3), symbol="AAA26OCT100CE"), None)}
    service = _watching(book)

    async def quotes(contracts):
        return dict(book)
    service._option_quotes = quotes
    assert asyncio.run(service._stop_watch([idea], now)) == frozenset({"AAA"})
    book["AAA26OCT100CE"] = (_quote(10.4, now + timedelta(seconds=57), symbol="AAA26OCT100CE"), None)
    assert asyncio.run(service._stop_watch([idea], now + timedelta(seconds=60))) == frozenset({"AAA"})
    assert asyncio.run(service._stop_watch([{**idea, "status": "CLOSED"}], now + timedelta(seconds=120))) == frozenset()
    assert service._stop_crossed == {}

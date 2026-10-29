"""T-939: a staged option stop is saved within one fast pass of a fresh live quote crossing it.

16 Oct live copy (ticket T-939, T-859 report): option stops were saved a median 861 s after the 1-minute stop bar
closed. STOP_HIT is decided only when the fast pass re-simulates an underlying's closed 1-minute bars
(lifecycle.step_option: bar low <= stop), one underlying at a time at 2 history requests/s, and an ACTIVE-only
underlying came after every entry-pending one in a budget-bound, stall-prone armed lane (16 Oct: ~30-36
entry-pending underlyings, 7-11 ACTIVE-only; entries were late too, median 425 s), so its stop bar waited for its
turn. The fix is work order only: one batch live quote of the ACTIVE staged contracts per pass; an idea whose fresh
quote is at / through its stop puts its underlying first (its own chunk). The exit rule, stop levels and fills are
unchanged; a stale or missing quote moves nothing and is reported (STALE / UNAVAILABLE), never a silent miss.
Fixed clock (frozen pass times), fake Kite bars and fake option quotes; no network. T-1732: the passes run on the
T-267 virtual loop, so the 0.2 s pass budget and the fake round trips are virtual seconds (was ~4 s of real wall time
per test).
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

from orchestrator.ideas import service as service_module
from orchestrator.ideas import stop_watch as stop_watch_module
from orchestrator.ideas.pacing import PassTuning
from orchestrator.tests.fake_kite import SESSION, at_ist, build_service, lifecycle_only
from orchestrator.tests.test_ideas_latency_t267 import VirtualPasses

UTC = timezone.utc
NOW = at_ist(SESSION, "11:17").astimezone(UTC)


def _quote(ltp: float, at: datetime, source: str = "KITE_LIVE", symbol: str = "X26OCT100CE") -> dict:
    return {"tradingsymbol": symbol, "source": source, "timestamp": at.isoformat(),
            "leg": {"tradingsymbol": symbol, "lastPrice": ltp, "bidprice": ltp - 0.05, "askPrice": ltp + 0.05}}


def _pass(virtual, service, hhmm: str) -> None:
    virtual.run(service.fast_pass(at_ist(SESSION, hhmm).astimezone(UTC)))


def _armed_session(virtual, tmp_path, monkeypatch):
    """40 staged ideas ACTIVE by 11:15 on full-budget passes; returns (service, kite, target idea): the ACTIVE idea
    checked LAST on the latest pass, so the old least-recently-checked order reaches it last on a short pass."""
    service, kite, names = build_service(tmp_path, symbols=60, watch=5, scale=100.0, monkeypatch=monkeypatch)
    lifecycle_only(monkeypatch)   # stop timing alone: the T-1006 loss filters have their own test
    kite.breakout = set(range(1, 41))
    kite.prices = {names[t - 1]: 101.5 for t in kite.breakout}
    service.tuning = PassTuning(fast_budget_s=30.0, slow_budget_s=30.0, cycle_sleep_s=1.0, concurrency=2)
    for hhmm in ("11:00", "11:05", "11:10", "11:15"):
        _pass(virtual, service, hhmm)
    stored = service.store.ideas(None, 5000, SESSION.isoformat(), False, 0, "none")
    active = [i for i in stored if i["status"] == "ACTIVE" and i["family"] in service_module.STAGED_FAMILIES]
    assert len(active) >= 30, [i["status"] for i in stored]
    target = max(active, key=lambda i: service._staged_seen.get(i["symbol"], 0.0))
    token, stop = target["contract"]["instrument_token"], target["stop"]
    real = kite.price_at

    def price_at(tok: int, minutes: float, today: bool) -> float:   # the premium falls through the stop at 11:16
        if tok == token and today and minutes >= 121:
            return round(max(0.1, stop * 0.6), 2)
        return real(tok, minutes, today)
    kite.price_at = price_at
    service.tuning = PassTuning(fast_budget_s=0.2, slow_budget_s=30.0, cycle_sleep_s=1.0, concurrency=2)
    return service, kite, target


def _after(service, idea_id: str) -> dict:
    return service.store.ideas(None, 5, None, False, 0, "full", idea_id=idea_id)[0]


def test_stop_alert_latency_fresh_quote_through_the_stop_is_saved_within_one_pass(tmp_path, monkeypatch):
    """Old code: the stopped underlying is the most recently checked ACTIVE one, a short pass never reaches it and
    the STOP_HIT waits for the rotation (16 Oct: a median 861 s). Now the fresh quote puts it first: the 11:16 stop
    bar (closed 11:17) is saved by the 11:17 pass, and the exit is still the bar rule's (at the bar close)."""
    with VirtualPasses(monkeypatch) as virtual:
        service, kite, target = _armed_session(virtual, tmp_path, monkeypatch)
        ts = target["contract"]["tradingsymbol"]
        kite.option_book[ts] = _quote(round(target["stop"] * 0.6, 2), NOW - timedelta(seconds=2), symbol=ts)
        _pass(virtual, service, "11:17")
        assert service.state["timeliness"]["fast_skipped"] > 0                     # the budget really binds
        idea = _after(service, target["idea_id"])
        closing = [e for e in idea["events"] if e["type"] in ("STOP_HIT", "TRAILING_STOP_HIT")]
        assert idea["status"] == "CLOSED" and closing, [e["type"] for e in idea["events"]]
        stop_event = closing[-1]
        # the 1-minute stop bar's close = this pass's (frozen) clock: saved by the first pass after the bar closed
        # (detected_at is the store's wall clock, so the frozen test reads the latency from the pass time instead)
        assert stop_event["at"] == at_ist(SESSION, "11:17").isoformat()
        assert kite.option_quote_requests >= 1
        view = service.state["timeliness"]["stop_watch"]
        row = next(r for r in view["ideas"] if r["idea_id"] == target["idea_id"])
        assert row["state"] == stop_watch_module.STOP_CROSSED and view["counts"][stop_watch_module.STOP_CROSSED] >= 1


def test_stop_alert_latency_a_stale_quote_through_the_stop_moves_nothing(tmp_path, monkeypatch):
    """Fail closed: a quote older than IDEAS_QUOTE_MAX_AGE_SECONDS (60 s) never reorders, so the short pass still
    does not reach the underlying, and the verdict says STALE with its age."""
    with VirtualPasses(monkeypatch) as virtual:
        service, kite, target = _armed_session(virtual, tmp_path, monkeypatch)
        ts = target["contract"]["tradingsymbol"]
        kite.option_book[ts] = _quote(round(target["stop"] * 0.6, 2), NOW - timedelta(seconds=120), symbol=ts)
        _pass(virtual, service, "11:17")
        assert _after(service, target["idea_id"])["status"] == "ACTIVE"
        row = next(r for r in service.state["timeliness"]["stop_watch"]["ideas"] if r["idea_id"] == target["idea_id"])
        assert row["state"] == stop_watch_module.STOP_STALE and "120s old" in row["reason"]


def test_stop_alert_latency_a_missing_quote_is_reported_unavailable(tmp_path, monkeypatch):
    with VirtualPasses(monkeypatch) as virtual:
        service, kite, target = _armed_session(virtual, tmp_path, monkeypatch)
        _pass(virtual, service, "11:17")                                                # option_book empty: no answer
        view = service.state["timeliness"]["stop_watch"]
        row = next(r for r in view["ideas"] if r["idea_id"] == target["idea_id"])
        assert row["state"] == stop_watch_module.STOP_UNAVAILABLE and row["reason"]
        counts = view["counts"]
        assert counts[stop_watch_module.STOP_UNAVAILABLE] == view["active"] and counts[stop_watch_module.STOP_CROSSED] == 0
        assert _after(service, target["idea_id"])["status"] == "ACTIVE"


def test_stop_alert_latency_quote_verdicts():
    now = datetime(2026, 10, 16, 5, 0, tzinfo=UTC)
    fresh = now - timedelta(seconds=5)
    sm = service_module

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


def test_stop_alert_latency_crossed_underlying_goes_first_in_the_armed_lane():
    from orchestrator.ideas.service import IdeasService
    service = IdeasService.__new__(IdeasService)
    service.tuning, service._staged_seen, service._started_at = PassTuning(), {"ZZZ": 1.0}, 0.0
    targets = [("NIFTY 50", 256265, "NIFTY"), ("AAA", 1, "AAA"), ("PQR", 2, "PQR"), ("ZZZ", 3, "ZZZ")]
    ideas = [{"symbol": "PQR", "status": "PENDING"}, {"symbol": "AAA", "status": "ACTIVE"},
             {"symbol": "ZZZ", "status": "ACTIVE"}]
    distance = {"AAA": 0.0, "PQR": 0.0, "ZZZ": 0.0}
    armed, _ = service._fast_lanes(targets, ideas, distance, True)
    assert [t[0] for t in armed] == ["NIFTY 50", "PQR", "AAA", "ZZZ"]       # unchanged without a crossed stop
    armed, _ = service._fast_lanes(targets, ideas, distance, True, stop_first=frozenset({"ZZZ"}))
    assert [t[0] for t in armed] == ["ZZZ", "NIFTY 50", "PQR", "AAA"]


def test_stop_alert_latency_a_crossing_stays_first_until_the_idea_closes():
    """Sticky: a quote seen through the stop mid-bar keeps the underlying first on the next pass even if the next
    quote is back above (that bar's low is through the stop); it is forgotten once the idea is no longer ACTIVE."""
    from orchestrator.ideas.service import IdeasService
    service = IdeasService.__new__(IdeasService)
    service.tuning, service.state, service._stop_crossed = PassTuning(), {}, {}
    service._stop_watch_incidents = service_module.stop_watch_incidents()   # T-1834: made in __init__, which __new__ skips
    service._stop_watch_clean_since = None   # T-1990: made in __init__ too
    now = datetime(2026, 10, 16, 5, 0, tzinfo=UTC)
    idea = {"idea_id": "I1", "symbol": "AAA", "status": "ACTIVE", "family": "STAGED_BREAKOUT", "stop": 10.0,
            "contract": {"tradingsymbol": "AAA26OCT100CE"}}
    book = {"AAA26OCT100CE": (_quote(9.9, now - timedelta(seconds=3), symbol="AAA26OCT100CE"), None)}

    async def quotes(contracts):
        return dict(book)
    service._option_quotes = quotes
    assert asyncio.run(service._stop_watch([idea], now)) == frozenset({"AAA"})
    book["AAA26OCT100CE"] = (_quote(10.4, now + timedelta(seconds=57), symbol="AAA26OCT100CE"), None)
    assert asyncio.run(service._stop_watch([idea], now + timedelta(seconds=60))) == frozenset({"AAA"})
    assert asyncio.run(service._stop_watch([{**idea, "status": "CLOSED"}], now + timedelta(seconds=120))) == frozenset()
    assert service._stop_crossed == {}

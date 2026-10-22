"""T-1335 (owner 22 Oct 2026 13:45: "hard to exit card ... should be kept under check and watch for liquidity").

The monitor worker pass judges every open option leg and pending option card with risk.yaml option_quality from the ONE
batched quote read (old code: the legs were judged with limits={}, so every leg read NO_QUOTE "limit missing"), and the
one alert service raises LIQUIDITY_WORSENED (an open leg's fresh quote is past a limit or has no bid) and
LIQUIDITY_IMPROVED (it clears by the alerts.yaml liquidity_hysteresis margin; a thin idea card clears likewise). A read
that is not fresh holds an open alert with its reason and age and never fires IMPROVED.
Every quote and position here is SIMULATED; no Kite, no network, no orders."""
from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta, timezone

import pytest

from orchestrator.alerts import service
from orchestrator.alerts.facts import LIQUIDITY_IMPROVED, LIQUIDITY_WORSENED
from orchestrator.ideas import journal, liquidity, monitor
from orchestrator.ideas.store import IdeaStore

UTC = timezone.utc
T0 = datetime(2026, 10, 22, 5, 0, tzinfo=UTC)   # 10:30 IST, SIMULATED
LIMITS = {"max_spread_pct": 2.0, "min_volume_lots": 100, "min_oi_lots": 500}


def _answer(bid=9.9, ask=10.0, at_=None, volume=200_000, oi=900_000, read=None, source="KITE_WS_LIVE", symbol="X26OCT100CE"):
    quote = {"tradingsymbol": symbol, "source": source, "timestamp": (at_ or T0 - timedelta(seconds=5)).isoformat(),
             "lot_size": 1000, "strike": 100.0, "option_type": "CE",
             "leg": {"tradingsymbol": symbol, "bidprice": bid, "askPrice": ask, "lastPrice": ask,
                     "totalTradedVolume": volume, "openInterest": oi}}
    if read:
        quote["cache_read"] = {"read": read, "cache_age_s": 40.0}
    return quote, None


@pytest.fixture
def store(tmp_path):
    s = IdeaStore(tmp_path / "orchestrator.sqlite3", "LIVE")
    s.initialize()
    return s


def _quote(spread: float, bid: float = 9.9, volume_lots: float = 200, oi_lots: float = 900) -> dict:
    verdict = "THIN" if spread > LIMITS["max_spread_pct"] or volume_lots < 100 or oi_lots < 500 else "OK"
    return {"verdict": verdict, "bid": bid, "ask": bid * (1 + spread / 100), "spread_pct": spread,
            "volume_lots": volume_lots, "oi_lots": oi_lots, "limits": LIMITS, "as_of": T0.isoformat(), "reasons": []}


def _leg(quote: dict, fresh: bool = True, why: str | None = None) -> dict:
    return {"subject": "pos:P1", "position_id": "P1", "tradingsymbol": "X26OCT100CE", "quote": quote, "fresh": fresh,
            "why": why, "age_s": 5.0 if fresh else 95.0, "title": "SIMULATED X OCT 100 CE"}


def _alerts(conn) -> dict[str, dict]:
    rows = conn.execute("SELECT kind, state, fire_no, detail_json FROM alerts").fetchall()
    return {r[0]: {"state": r[1], "fire_no": r[2], "detail": json.loads(r[3] or "{}")} for r in rows}


def test_liquidity_watch_legs_are_judged_with_the_real_limits_from_one_quote_read():
    calls = []

    async def quotes(contracts):
        calls.append([c["tradingsymbol"] for c in contracts])
        return {"X26OCT100CE": _answer(bid=9.0, ask=10.0), "Y26OCT200PE": _answer(symbol="Y26OCT200PE")}
    state = {"active": [{"position_id": "P1", "key": "P1", "tradingsymbol": "X26OCT100CE", "lot_size": 1000,
                         "quantity": 1000, "side": "BUY", "ltp": 10.0, "underlying": "X"}],
             "pending": [{"event_id": "e1", "title": "SIMULATED", "payload": {"idea_id": "I1", "symbol": "Y",
                          "contract": {"tradingsymbol": "Y26OCT200PE", "lot_size": 1000, "option_type": "PE", "strike": 200.0}}}]}
    asyncio.run(monitor._exit_values(state, quotes, T0))
    leg = state["active"][0]["exit_liquidity"]
    assert leg["verdict"] == "THIN", "old code judged the open legs with limits={}: always NO_QUOTE (limit missing)"
    assert len(calls) == 1 and sorted(calls[0]) == ["X26OCT100CE", "Y26OCT200PE"], "one batched read, no extra request"
    watch = {s["subject"]: s for s in state["liquidity_watch"]}
    assert watch["pos:P1"]["quote"]["verdict"] == "THIN" and watch["pos:P1"]["fresh"] is True
    assert watch["idea:I1"]["quote"]["verdict"] == "OK" and watch["idea:I1"]["quote"]["limits"]["max_spread_pct"] == 2.0
    # the worker pass reads the cards even with no open leg: still exactly one request
    calls.clear()
    cards_only = {"active": [], "pending": state["pending"]}
    asyncio.run(monitor._exit_values(cards_only, quotes, T0, watch=True))
    assert len(calls) == 1 and [s["subject"] for s in cards_only["liquidity_watch"]] == ["idea:I1"]
    calls.clear()
    asyncio.run(monitor._exit_values({"active": [], "pending": state["pending"]}, quotes, T0))   # a GET: no read
    assert calls == []


def test_liquidity_watch_read_state_is_fresh_only_for_a_live_recent_first_hand_read():
    assert liquidity.read_state(_answer(), T0)[0] is True
    assert liquidity.read_state(_answer(read="STALE_CACHE"), T0)[0] is False
    assert liquidity.read_state(_answer(read="LAST_LIVE"), T0)[0] is False
    assert liquidity.read_state(_answer(at_=T0 - timedelta(seconds=120)), T0)[:1] == (False,)
    assert liquidity.read_state(_answer(source="DEMO"), T0)[0] is False
    assert liquidity.read_state((None, "Insight is still fetching this quote from Kite (next read)"), T0) == (
        False, "Insight is still fetching this quote from Kite (next read)", None)


def test_liquidity_watch_spread_oscillating_around_the_limit_raises_one_alert(store):
    with store.connect() as conn:
        for i, spread in enumerate((2.5, 1.95, 2.1, 2.6, 1.85)):   # never better than 2 x (1 - 0.1) = 1.8
            service.report_liquidity_in(conn, [_leg(_quote(spread))], T0 + timedelta(minutes=i))
        got = _alerts(conn)
        assert got[LIQUIDITY_WORSENED]["state"] == "FIRING" and got[LIQUIDITY_WORSENED]["fire_no"] == 1
        assert LIQUIDITY_IMPROVED not in got, "no improvement inside the hysteresis band"
        service.report_liquidity_in(conn, [_leg(_quote(1.5))], T0 + timedelta(minutes=6))
        got = _alerts(conn)
        assert got[LIQUIDITY_WORSENED]["state"] == "RESOLVED"
        assert got[LIQUIDITY_IMPROVED]["state"] == "FIRING" and got[LIQUIDITY_IMPROVED]["detail"]["spread_pct"] == 1.5
        service.report_liquidity_in(conn, [_leg(_quote(1.5))], T0 + timedelta(minutes=7))
        assert _alerts(conn)[LIQUIDITY_IMPROVED]["state"] == "FIRING", "IMPROVED is not cleared by the next pass"


def test_liquidity_watch_no_bid_worsens_an_ok_leg(store):
    with store.connect() as conn:
        service.report_liquidity_in(conn, [_leg({**_quote(1.0), "verdict": "NO_QUOTE", "bid": None})], T0)
        assert _alerts(conn)[LIQUIDITY_WORSENED]["state"] == "FIRING"


def test_liquidity_watch_stale_read_neither_clears_nor_fires(store):
    with store.connect() as conn:
        service.report_liquidity_in(conn, [_leg(_quote(3.0))], T0)
        stale = _leg(_quote(1.0), fresh=False, why="STALE_CACHE copy of an earlier read (a fresh read is being fetched)")
        service.report_liquidity_in(conn, [stale], T0 + timedelta(minutes=1))
        got = _alerts(conn)
        assert got[LIQUIDITY_WORSENED]["state"] == "FIRING", "a stale read must hold the open alert"
        assert got[LIQUIDITY_WORSENED]["detail"]["read"] == "UNAVAILABLE"
        assert "STALE_CACHE" in got[LIQUIDITY_WORSENED]["detail"]["reason"] and got[LIQUIDITY_WORSENED]["detail"]["age_s"] == 95.0
        assert LIQUIDITY_IMPROVED not in got
        service.report_liquidity_in(conn, [], T0 + timedelta(minutes=2))   # the position closed: no longer watched
        assert _alerts(conn)[LIQUIDITY_WORSENED]["state"] == "RESOLVED"


def test_liquidity_watch_thin_idea_improves_only_on_a_fresh_read_and_once(store):
    journal.ensure_schema(store)
    with store.connect() as conn:
        conn.execute("INSERT INTO idea_alert_snapshots (event_id, idea_id, mode, first_shown_at, quote_verdict)"
                     " VALUES ('e1', 'I1', 'LIVE', ?, 'THIN')", (T0.isoformat(),))
        idea = {"subject": "idea:I1", "idea_id": "I1", "tradingsymbol": "X26OCT100CE", "quote": _quote(1.0), "age_s": 5.0}
        service.report_liquidity_in(conn, [{**idea, "fresh": False, "why": "pending"}], T0)
        assert _alerts(conn) == {}, "never IMPROVED on a read that is not fresh"
        service.report_liquidity_in(conn, [{**idea, "fresh": True}], T0 + timedelta(minutes=1))
        assert _alerts(conn)[LIQUIDITY_IMPROVED]["state"] == "FIRING"
        service.report_liquidity_in(conn, [{**idea, "fresh": True}], T0 + timedelta(minutes=2))
        assert _alerts(conn)[LIQUIDITY_IMPROVED]["fire_no"] == 1
        other = {**idea, "subject": "idea:I2", "idea_id": "I2", "fresh": True}   # never THIN: nothing to say
        service.report_liquidity_in(conn, [other], T0 + timedelta(minutes=3))
        assert set(_alerts(conn)) == {LIQUIDITY_IMPROVED}

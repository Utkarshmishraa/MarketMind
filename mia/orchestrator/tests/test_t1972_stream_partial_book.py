"""T-1972 RECURRING (held "Watch only" option cards read "no live quote"; T-1990 "no live quote came back" for stock
options). T-2112 joined the held lane to the display quote read; what was left is the stream read itself.

Root cause: a display read (ws_quotes.fetch quiet=True) answered only a fresh COMPLETE book (to_quote: ltp, bid, ask,
volume, OI) or a QUIET contract (no packet for over 10 s). A FRESH packet whose book is not complete (one side of the
depth empty: the collector's _book drops a level with no quantity; the usual shape of a thin stock option) was neither,
so it was dropped although the engine held its price: the card waited on the REST batch and said "no live quote (the
live quote is being fetched in the background)". It is now answered for DISPLAY, labelled, and never stored in the gate
cache (liquidity.stream_display; read STREAM_PARTIAL is a NOT_FRESH_READS read), so no gate or approval reads it.

Real key shapes (live 29 Oct monitor?view=desk held rows): tradingsymbol LAURUSLABS26NOV2220CE, instrument_token
34598658 (int), the engine's /ticks/latest body keyed by the token as a string. The lane-identity test pins the T-1972
lesson (29 Oct hotfix emptied the Desk): the quote step never adds, drops or moves a lane row.

Fixed clock, synthetic quotes only (SIMULATED test data). No Kite, no network, no orders."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta

import orchestrator.loopback_url as loopback
from orchestrator import clock as clk
from orchestrator.ideas import liquidity, monitor, ws_quotes
from orchestrator.ideas.series import IST
from orchestrator.tests.test_backtest_gate import gate_root, live_store  # noqa: F401
from orchestrator.tests.test_t1357_negative_expectancy_hold import cells  # noqa: F401
from orchestrator.tests.test_t2112_desk_live_quotes import LANES, NOW as ROUTE_NOW, _bodies, _lanes, _store

REAL_PREFETCH = liquidity.prefetch_contract_quotes   # the conftest stubs it per test; this module runs the real read
NOW = datetime(2026, 10, 1, 11, 30, tzinfo=IST)


def _tick(now, age, bid=True, ask=True):
    t = {"ltp": 50.5, "exchange_ts": (now - timedelta(seconds=age)).isoformat(), "age_s": age, "recv_epoch": 1.0,
         "volume": 1200, "oi": 9000}
    if bid:
        t["bid"] = 50.2
    if ask:
        t["ask"] = 50.8
    return t


def _engine(monkeypatch, ticks: dict[int, dict]):
    """The signal engine's GET /ticks/latest (tier C) answering ``ticks`` (keyed by the string token, as live)."""
    class Resp:
        status_code = 200

        def __init__(self, body):
            self._body = body

        def json(self):
            return self._body

    class Client:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def get(self, url, params=None):
            asked = [int(t) for t in params["tokens"].split(",")]
            return Resp({"ws": {"connected": True, "symbol_live_after_s": 180}, "subscribed": asked,
                         "ticks": {str(t): v for t, v in ticks.items() if t in asked}})
    monkeypatch.setattr(loopback, "service_client", lambda timeout, **k: Client())
    monkeypatch.setattr(liquidity, "prefetch_contract_quotes", REAL_PREFETCH)
    monkeypatch.setattr(liquidity, "market_closed", lambda now: False)

    async def rest_pending(symbols, client_factory):   # Insight's REST batch has not answered (slow / quote budget)
        return {}
    monkeypatch.setattr(liquidity, "_load_batch", rest_pending)
    liquidity.CACHE.clear()


def _held(sym: str, token: int) -> dict:
    return {"event_id": sym, "status": "HELD_BACKTEST", "category": "OPTION_IDEA",
            "payload": {"kind": "OPTION", "event_type": "NEW_IDEA", "price": 50.0,
                        "contract": {"tradingsymbol": sym, "instrument_token": token, "exchange": "NFO",
                                     "lot_size": 425, "option_type": "CE", "strike": 2220.0,
                                     "underlying": "LAURUSLABS"}}}


def test_a_fresh_one_sided_stream_packet_is_shown_on_the_held_card(monkeypatch):
    monkeypatch.setattr(clk, "now", lambda *a, **k: NOW)
    _engine(monkeypatch, {34598658: _tick(NOW, 2, ask=False), 34598659: _tick(NOW, 2), 34598660: _tick(NOW, 300)})
    one_sided, full, silent = (_held("LAURUSLABS26NOV2220CE", 34598658), _held("LAURUSLABS26NOV2240CE", 34598659),
                               _held("LAURUSLABS26NOV2260CE", 34598660))
    assert asyncio.run(liquidity.attach_display_quotes([one_sided, full, silent], {"HELD_BACKTEST"}, NOW)) == 3
    q = one_sided["quote_display"]
    # old code: UNAVAILABLE "the live quote is being fetched in the background" although the engine held 50.5
    assert (q["state"], q["ltp"], q["bid"], q["ask"]) == ("LIVE", 50.5, 50.2, None), q
    assert q["read"] == "STREAM_PARTIAL" and q["source"] == "KITE_WS_LIVE"
    assert full["quote_display"]["state"] == "LIVE" and full["quote_display"]["read"] == "WEBSOCKET"   # unchanged
    # a packet beyond the stream's liveness window is still not vouched for: said, never a silent blank
    assert silent["quote_display"]["state"] == "UNAVAILABLE" and "background" in silent["quote_display"]["reason"]


def test_a_partial_book_never_reaches_a_gate_read(monkeypatch):
    monkeypatch.setattr(clk, "now", lambda *a, **k: NOW)
    _engine(monkeypatch, {34598658: _tick(NOW, 2, ask=False)})
    contract = _held("LAURUSLABS26NOV2220CE", 34598658)["payload"]["contract"]
    answers = asyncio.run(liquidity.prefetch_contract_quotes([contract], wait=False))
    answer = answers["LAURUSLABS26NOV2220CE"]
    assert answer[0]["leg"]["lastPrice"] == 50.5
    assert liquidity.read_state(answer, NOW)[0] is False                 # never a fresh read for a gate
    assert liquidity._cached("LAURUSLABS26NOV2220CE") == (None, None)    # never stored in the gate cache
    # the gate's own stream read (quiet=False) still refuses an incomplete book (fail closed)
    assert asyncio.run(ws_quotes.fetch({"LAURUSLABS26NOV2220CE": contract})) == {}


def test_the_partial_book_quote_never_changes_a_lane_row(tmp_path, cells, monkeypatch):  # noqa: F811
    """Every Desk lane's rows (ids and order) are identical with no held quote step and with the real stream read
    answering a one-sided book (both monitor views)."""
    _store(tmp_path, monkeypatch)

    async def no_quotes(store, cfg, now):
        return {}
    with monkeypatch.context() as m:
        m.setattr(monitor, "held_display_quotes", no_quotes)
        before = [_lanes(b) for b in _bodies(tmp_path)]
    assert before[0]["held"] and any(before[0][k] for k in LANES if k != "held")   # more than one lane fills
    monkeypatch.setattr(clk, "now", lambda *a, **k: ROUTE_NOW)
    _engine(monkeypatch, {1: _tick(ROUTE_NOW, 2, ask=False)})   # the scenario's contracts carry token 1
    bodies = _bodies(tmp_path)
    assert [_lanes(b) for b in bodies] == before
    for body in bodies:
        states = [(r.get("quote_display") or {}).get("state") for r in body["queue"]["held"]]
        assert "LIVE" in states, states   # old code: no held card got the engine's one-sided price
        assert all("liquidity" not in r for r in body["queue"]["held"])   # display only

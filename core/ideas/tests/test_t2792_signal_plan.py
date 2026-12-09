"""T-2792 (owner 5 Nov 2026 06:35: held trades follow the latest MarketMind signal levels): the ideas service answers
the latest ACTIVE signal plan of a contract (GET /api/ideas/signal-plan) for the Tracker's plan recheck: the newest open
idea on that exact contract and side, with its stop as it stands now (trailed) and its targets. SIMULATED rows, fixed
times; no Kite, no network, no orders. Fails on the old code: no such store read or route existed."""
from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

from fastapi import APIRouter, FastAPI
from fastapi.testclient import TestClient

from ideas.ideas.levels import latest_signal_plan
from ideas.ideas.picks_rows import OPEN_STATUSES
from ideas.ideas.router import config_personal
from ideas.ideas.store import IdeaStore

SYMBOL = "NIFTY26NOV23450CE"


def _store(tmp_path, mode="LIVE"):
    store = IdeaStore(tmp_path / "ideas.sqlite3", mode)
    store.initialize()
    return store


def _idea(store, idea_id, entry_at, stop, targets, status="ACTIVE", side="BUY", symbol=SYMBOL, mode="LIVE"):
    payload = {"idea_id": idea_id, "kind": "OPTION", "symbol": "NIFTY", "side": side, "family": "STAGED_BREAKOUT",
               "stop": stop, "targets": targets, "status": status,
               "contract": {"tradingsymbol": symbol, "exchange": "NFO"}}
    with store.connect() as conn:
        conn.execute("INSERT INTO ideas (idea_id, mode, kind, symbol, side, family, horizon, status, opened_session,"
                     " entry_at, updated_at, payload_json) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                     (idea_id, mode, "OPTION", "NIFTY", side, "STAGED_BREAKOUT", "OPTION", status, entry_at[:10],
                      entry_at, entry_at, json.dumps(payload)))


def _event(store, idea_id, type_, at):
    with store.connect() as conn:
        conn.execute("INSERT INTO idea_events (event_id, idea_id, mode, type, at, price, detail_json, message)"
                     " VALUES (?,?,?,?,?,?,?,?)", (f"{idea_id}-{type_}-{at}", idea_id, "LIVE", type_, at, 600.0, "{}", "SIM"))


def test_the_newest_open_idea_on_the_contract_is_the_signal_plan(tmp_path):
    store = _store(tmp_path)
    _idea(store, "old", "2026-11-05T09:30:00+05:30", 436.10, [576.65, 627.90, 681.15])
    _idea(store, "new", "2026-11-05T10:42:00+05:30", 450.00, [590.00, 640.10, 690.00])
    _idea(store, "closed", "2026-11-05T11:00:00+05:30", 470.0, [600.0], status="STOPPED")     # not open
    _idea(store, "short", "2026-11-05T11:05:00+05:30", 700.0, [500.0], side="SELL")           # other side
    _idea(store, "other", "2026-11-05T11:10:00+05:30", 10.0, [20.0], symbol="NIFTY26NOV23500CE")
    _event(store, "new", "STOP_TRAILED", "2026-11-05T11:20:00+05:30")
    plan = store.latest_signal_plan(SYMBOL.lower(), "buy", OPEN_STATUSES)
    assert plan["idea_id"] == "new" and plan["stop"] == 450.0 and plan["targets"] == [590.0, 640.1, 690.0]
    assert plan["signal_at"] == "2026-11-05T10:42:00+05:30" and plan["levels_at"] == "2026-11-05T11:20:00+05:30"
    assert store.latest_signal_plan(SYMBOL, "SELL", OPEN_STATUSES)["idea_id"] == "short"
    assert store.latest_signal_plan("NIFTY26NOV99999CE", "BUY", OPEN_STATUSES) is None


def test_replay_rows_are_never_a_signal_and_an_idea_without_a_stop_is_a_plan_without_one(tmp_path):
    store = _store(tmp_path)
    _idea(store, "replay", "2026-11-05T10:00:00+05:30", 450.0, [600.0], mode="REPLAY")
    assert store.latest_signal_plan(SYMBOL, "BUY", OPEN_STATUSES) is None
    _idea(store, "nostop", "2026-11-05T10:05:00+05:30", None, [600.0])   # T-4329: not "no idea"
    plan = store.latest_signal_plan(SYMBOL, "BUY", OPEN_STATUSES)
    assert plan["idea_id"] == "nostop" and plan["stop"] is None and plan["targets"] == [600.0]


def test_the_route_answers_active_no_signal_and_unavailable(tmp_path):
    store = _store(tmp_path)
    _idea(store, "new", "2026-11-05T10:42:00+05:30", 450.0, [590.0, 640.1])
    router = APIRouter()
    config_personal.register(router, SimpleNamespace(config=None, service=SimpleNamespace(store=store), live=None))
    app = FastAPI()
    app.include_router(router)
    client = TestClient(app)
    body = client.get("/api/ideas/signal-plan", params={"tradingsymbol": SYMBOL, "side": "BUY"}).json()
    assert body["status"] == "ACTIVE" and body["idea_id"] == "new" and body["targets"] == [590.0, 640.1]
    none = client.get("/api/ideas/signal-plan", params={"tradingsymbol": SYMBOL, "side": "SELL"}).json()
    assert none["status"] == "NO_SIGNAL"
    assert asyncio.run(latest_signal_plan(SimpleNamespace(store=None), SYMBOL, "BUY"))["status"] == "UNAVAILABLE"

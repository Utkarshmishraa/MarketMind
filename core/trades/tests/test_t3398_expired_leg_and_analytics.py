"""T-3398 (account B live 12 Nov 2026 19:30). Fixtures only, fixed clocks; rows shaped like account B's (``account_id``
'second', its position keys prefixed with the account id); no live account body.

1. An option whose contract expired today (SENSEX 12 Nov 82600 CE, last 0.05, still in Kite's positions on the expiry
   evening) read as an open leg with "no stop" / "Set a stop". After its expiry day's F&O trading has ended
   (shared.session on the Tracker's calendar) it reads expired: settled at the last price, no stop / target / risk, no
   stop alarm, on every account.
2. "Trades analytics build failed: error ValueError" since B's legs arrived: booked_days.booked_by_day split every
   contract key into exactly three names, and a further account's key (``second|BFO|...|NRML``, from its carried record
   or its tagged fills) has four. The analytics now read one account at a time (default the main book's)."""
from __future__ import annotations

import asyncio
from datetime import date, datetime, timezone

import httpx
import pytest

from trades import analytics_router, booked_days, view_parts
from trades.personal_config import contract_expired, PersonalConfig
from trades.personal_trades import IST, PersonalTracker
from trades.storage import TradeRepository

B_KEY = "second|BFO|SENSEX26N1282600CE|NRML"
A_KEY = "NFO|NIFTY26N1725300CE|NRML"


def _ist(day, hour, minute=0):
    return datetime(2026, 11, day, hour, minute, tzinfo=IST)


def _session(at):
    return datetime.fromisoformat(at).astimezone(IST).date().isoformat()


@pytest.fixture()
def tracker(tmp_path):
    repo = TradeRepository(tmp_path / "t.sqlite3")
    repo.initialize()
    t = PersonalTracker(repo, PersonalConfig())
    t.initialize()
    return t


def _b_leg(**extra):
    return {"id": "b1", "position_key": B_KEY, "status": "OPEN", "kind": "OPTION", "exchange": "BFO",
            "tradingsymbol": "SENSEX26N1282600CE", "product": "NRML", "side": "BUY", "quantity": 60, "lot_size": 20,
            "avg_price": 15.4, "ltp": 0.05, "pnl": -921.0, "expiry": "2026-11-12", "account_id": "second",
            "first_seen": "2026-11-12T04:00:00+00:00", **extra}


# ── 1. the expired contract ──

def test_a_contract_whose_expiry_day_has_ended_reads_expired_and_settled_at_its_last_price():
    cfg = PersonalConfig()
    got = contract_expired(_b_leg(), _ist(12, 19, 30).astimezone(timezone.utc), cfg)
    assert got is not None and got["expiry"] == "2026-11-12" and got["settle_price"] == 0.05
    assert "settled at 0.05" in got["text"] and got["ended_at"].startswith("2026-11-12T15:")
    # an earlier expiry is expired whatever the hour; a later one is not; mid-session on the expiry day it still trades
    assert contract_expired(_b_leg(expiry="2026-11-11"), _ist(13, 9, 0), cfg) is not None
    assert contract_expired(_b_leg(expiry="2026-11-19"), _ist(12, 19, 30), cfg) is None
    assert contract_expired(_b_leg(), _ist(12, 13, 0), cfg) is None
    assert contract_expired(_b_leg(expiry=None), _ist(12, 19, 30), cfg) is None


def test_the_expired_row_has_no_stop_target_risk_or_set_a_stop_on_any_account():
    """Old code: word 'no stop' (the web's next action 'Set a stop'), a target and 'No stop' risk."""
    expired = contract_expired(_b_leg(), _ist(12, 19, 30), PersonalConfig())
    for key in (B_KEY, A_KEY):
        item = {**_b_leg(position_key=key), "expired": expired, "risk_now": {"stop": None},
                "levels": {"targets": [30.0, 45.0]}, "time_facts": {"expires_today": True},
                "price": {"ltp": 0.05, "state": "market closed"}}
        row = view_parts.open_row(item)
        assert row["word"] == "expired" and row["stop"] is None and row["target"] is None and row["risk"] is None
        assert row["pnl"] == -921.0 and "settled at 0.05" in row["help"]
        assert not [c for c in row["chips"] if c["key"] == "expiry"]
    # the same leg before the end of its expiry day is the open leg it was
    live = view_parts.open_row({**_b_leg(), "expired": None, "risk_now": {"stop": None}})
    assert live["word"] == "no stop"


def test_an_expired_contract_raises_no_stop_target_or_plan_exit_alarm(tracker, monkeypatch):
    checked, timed = [], []

    async def levels(client, pos, now):
        checked.append(pos["id"])
    monkeypatch.setattr(tracker, "_check_levels", levels)
    monkeypatch.setattr(tracker, "_time_facts", lambda pos, now: timed.append(pos["id"]) or {})
    asyncio.run(tracker._check(None, _b_leg(), _ist(12, 19, 30)))
    tracker._time_check(_b_leg(), _ist(12, 19, 30))
    assert checked == [] and timed == []                       # old code: both ran on the expired leg
    asyncio.run(tracker._check(None, _b_leg(expiry="2026-11-19"), _ist(12, 19, 30)))
    tracker._time_check(_b_leg(expiry="2026-11-19"), _ist(12, 19, 30))
    assert checked == ["b1"] and timed == ["b1"]               # an unexpired leg is checked as before


# ── 2. the analytics of account B ──

def _fill(tid, side, qty, price, day, hour, symbol="SENSEX26N1282600CE", exchange="BFO"):
    return {"trade_id": tid, "order_id": f"o{tid}", "exchange": exchange, "symbol": symbol, "product": "NRML",
            "side": side, "quantity": qty, "price": price, "at": _ist(day, hour).astimezone(timezone.utc).isoformat()}


def test_a_further_accounts_carried_record_no_longer_breaks_the_calendar():
    """Old code: ValueError (too many values to unpack) on B's four-part key."""
    evidence = {B_KEY: [("2026-11-12", 60, 15.4)]}
    fills = [{**_fill("s1", "SELL", 60, 2.0, 12, 11), "account_id": "second"}]
    days = booked_days.booked_by_day(fills, _session, {B_KEY: "OPTION"}, None, evidence=evidence)
    assert days["2026-11-12"]["gross"] == round((2.0 - 15.4) * 60, 2) and days["2026-11-12"]["n_sells"] == 1
    assert days["2026-11-12"]["sold"] == {"SENSEX26N1282600CE|NRML"}


def test_the_stored_fills_are_read_per_account_and_keyed_to_its_legs(tmp_path):
    asked = []

    def journal(request):
        asked.append((request.url.params.get("session_date"), request.url.params.get("account")))
        items = [_fill("s1", "SELL", 60, 2.0, 12, 11)] if request.url.params.get("account") == "second" else \
            [_fill("a1", "BUY", 75, 100.0, 12, 10, "NIFTY26N1725300CE", "NFO")]
        return httpx.Response(200, json={"status": "AVAILABLE", "items": items, "available_sessions": ["2026-11-12"]})
    repo = TradeRepository(tmp_path / "j.sqlite3")
    repo.initialize()
    trk = PersonalTracker(repo, PersonalConfig(), transport=httpx.MockTransport(journal))
    trk.initialize()
    now = _ist(12, 19, 30)
    book = asyncio.run(booked_days.booked_fills(trk, now))
    second = asyncio.run(booked_days.booked_fills(trk, now, "second"))
    assert asked == [("2026-11-12", None), ("2026-11-12", "second")]   # the primary's read is the one it always was
    assert [f["trade_id"] for f in book["fills"]] == ["a1"] and "account_id" not in book["fills"][0]
    assert [(f["trade_id"], f["account_id"]) for f in second["fills"]] == [("s1", "second")]


def test_the_analytics_report_is_one_accounts_legs(tracker, monkeypatch):
    """Old code: one report over every account's closed legs (and the build failed on B's rows)."""
    def closed(start, end):
        leg = {"net_pnl": 100.0, "gross_pnl": 120.0, "exit_at": _ist(12, 15).isoformat(),
               "entry_at": _ist(12, 10).isoformat(), "product": "NRML"}
        return {"items": [{**leg, "id": "a", "tradingsymbol": "NIFTY26N1725300CE", "position_key": A_KEY},
                          {**leg, "id": "b", "tradingsymbol": "SENSEX26N1282600CE", "position_key": B_KEY,
                           "net_pnl": -921.0, "gross_pnl": -921.0, "quantity": None, "qty": 60}]}
    monkeypatch.setattr(tracker, "closed_trades", closed)
    now = _ist(12, 19, 30).astimezone(timezone.utc)
    stored = {"fills": [], "unusable": {}}
    book = analytics_router.compute(tracker, "month", "net", now, stored)
    second = analytics_router.compute(tracker, "month", "net", now, stored, account="second")
    assert book["account"]["id"] == "primary" and second["account"]["id"] == "second"
    assert book["coverage"]["trades"] == 1 and second["coverage"]["trades"] == 1
    assert book["overview"]["net_pnl"]["value"] == 100.0 and second["overview"]["net_pnl"]["value"] == -921.0


def test_the_closed_leg_names_its_position_key(tracker):
    """The per-account read and the tracked label of the closed list (view_parts.closed_row) need it; old: absent."""
    from trades.tests.test_personal_net_and_analytics import _closed_pos, _store
    _store(tracker, _closed_pos("a"))
    _store(tracker, _closed_pos("b", position_key="second|NFO|NIFTY26O0725000CE|NRML"))
    items = {i["id"]: i for i in tracker.closed_trades(date(2026, 10, 6), date(2026, 10, 6))["items"]}
    assert items["a"]["position_key"] == "NFO|NIFTY26O0725000CE|NRML"
    assert items["b"]["position_key"].startswith("second|")


def test_the_route_refuses_an_account_that_is_not_registered():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    class Prepared:
        async def get(self, period, basis, account=None):
            return {"account": account}
    app = FastAPI()
    app.include_router(analytics_router.analytics_router(Prepared()))
    client = TestClient(app)
    assert client.get("/api/trades/analytics?account=nobody").status_code == 422
    # T-3419: no choice is the main book's report, named, with the accounts a viewer can pick
    assert client.get("/api/trades/analytics").json()["account"] == "primary"
    assert client.get("/api/trades/analytics?account=primary").json()["account"] == "primary"

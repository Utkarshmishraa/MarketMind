"""T-3419 (owner 12 Nov 2026): the evening day review takes the Trades selector's account (a | b | both; default the
main book's). Old code: both Kite accounts' trades were summed in one "yours" tally. Fixed data and clock; no network."""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from shared.contracts import kite_session

TWO = (kite_session.KiteAccount("primary", "Account A", "tracked"),
       kite_session.KiteAccount("second", "Account B (main)", "book"))
A_TAG = {"id": "primary", "label": "Account A", "role": "tracked"}
AT = lambda d, hm: datetime.fromisoformat(f"{d}T{hm}:00+05:30").isoformat()   # noqa: E731


@pytest.fixture
def two(monkeypatch):
    monkeypatch.setattr(kite_session, "ACCOUNTS", TWO)


def test_the_day_review_is_one_accounts_trades(two):
    from ideas import personal_day_review as pdr
    now = datetime(2026, 11, 6, 9, 0, tzinfo=timezone.utc)
    items = [{"id": "b1", "status": "CLOSED", "tradingsymbol": "X", "closed_at": AT("2026-11-06", "10:00"),
              "opened_at": AT("2026-11-06", "09:30"), "net_since_entry": 100.0},
             {"id": "a1", "status": "CLOSED", "tradingsymbol": "Y", "closed_at": AT("2026-11-06", "10:00"),
              "opened_at": AT("2026-11-06", "09:30"), "net_since_entry": -900.0, "account": A_TAG}]

    async def today(_url):
        return {"items": items}, None
    app = FastAPI()
    app.include_router(pdr.build_router(fetch_today=today, mia_reader=lambda d: ([], "ledger", None), clock=lambda: now))
    client = TestClient(app)
    b = client.get("/api/ideas/personal/day-review").json()
    assert b["account"]["letter"] == "b" and b["yours"]["trades"] == 1         # old: 2 (both accounts in one tally)
    a = client.get("/api/ideas/personal/day-review?account=a").json()
    assert a["account"]["letter"] == "a" and a["yours"]["trades"] == 1
    both = client.get("/api/ideas/personal/day-review?account=both").json()
    assert [(r["account"]["letter"], [t["symbol"] for t in r["yours"]["items"]]) for r in both["accounts"]] == [
        ("a", ["Y"]), ("b", ["X"])]
    assert "yours" not in both                                                 # never one mixed tally
    assert len(asyncio.run(today(None))[0]["items"]) == 2                      # the tracker's answer is never changed

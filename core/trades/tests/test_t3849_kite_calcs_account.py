"""T-3849 (17 Nov 2026, both Kite accounts, read-only check): Trades' Kite charges check and Kite alerts gave Account B's
one answer, unlabelled, under every account choice.

Old code: GET /api/trades/personal/kite-charges and /kite-alerts ignored ``?account=``, asked market-data with no
account and kept one answer for every choice; nothing named the account. Fails on the old code: market-data is never
asked for ``account=primary`` and the answer has no ``account``. market-data is an httpx MockTransport answering per
account (SIMULATED figures); no Kite, no orders."""
from __future__ import annotations

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from shared.contracts import kite_session
from trades import kite_calcs
from trades.kite_calcs import kite_calcs_router

UUID = "550e8400-e29b-41d4-a716-446655440000"


@pytest.fixture(autouse=True)
def _two_accounts(monkeypatch):   # the owner's registry: A tracked, B the main book
    monkeypatch.setattr(kite_session, "ACCOUNTS", (kite_session.KiteAccount("primary", "Account A", "tracked"),
                                                   kite_session.KiteAccount("second", "Account B (main)", "book")))


def _charges(total):
    return {"orders": [{"exchange": "NFO", "tradingsymbol": "NIFTY26NOV24000CE", "transaction_type": "BUY",
                        "product": "NRML", "quantity": 75, "average_price": 100.0, "status": "OK",
                        "kite": {"total": total}, "model": {"total": total}, "diff": {"total": 0.0}}],
            "summary": {"priced": 1, "unmodelled": 0, "unmatched": 0, "kite_total": total, "model_total": total,
                        "diff": 0.0}, "fetched_at": "2026-11-17T15:40:00+05:30"}


ANSWERS = {   # account id -> (charges, alerts): A traded once and set one alert; B traded and set two
    "primary": (_charges(20.0), [{"uuid": UUID, "name": "A alert", "status": "enabled", "alert_count": 0}]),
    "second": (_charges(669.24), [{"uuid": "650e8400-e29b-41d4-a716-446655440000", "name": "B alert one",
                                   "status": "enabled", "alert_count": 0},
                                  {"uuid": "750e8400-e29b-41d4-a716-446655440000", "name": "B alert two",
                                   "status": "disabled", "alert_count": 0}])}


class MarketData:
    def __init__(self):
        self.asked: list[tuple[str, str | None]] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        account = request.url.params.get("account")
        self.asked.append((request.url.path, account))
        charges, alerts = ANSWERS.get(account or "second")   # no account: the book's key (B), as market-data does
        if request.url.path == kite_calcs.CHARGES_PATH:
            return httpx.Response(200, json=charges)
        if request.url.path == kite_calcs.ALERTS_PATH:
            return httpx.Response(200, json={"data": alerts, "as_of": "2026-11-17T10:00:00+00:00"})
        return httpx.Response(404)


def _http():
    md = MarketData()
    app = FastAPI()
    app.include_router(kite_calcs_router(clock=lambda: 0.0, transport=httpx.MockTransport(md)))
    return TestClient(app), md


def test_kite_calcs_account_a_reads_a_and_the_answer_names_account_a():
    http, md = _http()
    a = http.get(kite_calcs.CHARGES_ROUTE, params={"account": "a"}).json()
    assert md.asked == [(kite_calcs.CHARGES_PATH, "primary")]                   # old code: no account (B's key)
    assert a["kite_total"] == 20.0 and a["account"]["label"] == "Account A" and a["account"]["letter"] == "a"
    b = http.get(kite_calcs.CHARGES_ROUTE, params={"account": "b"}).json()
    assert b["kite_total"] == 669.24 and b["account"]["id"] == "second"         # old code: A's choice = B's answer
    default = http.get(kite_calcs.CHARGES_ROUTE).json()                         # no choice: the main book's, named
    assert default["account"]["id"] == "second" and md.asked[-1] == (kite_calcs.CHARGES_PATH, "second")
    alerts = http.get(kite_calcs.ALERTS_ROUTE, params={"account": "a"}).json()
    assert [r["name"] for r in alerts["rows"]] == ["A alert"] and alerts["account"]["id"] == "primary"
    assert md.asked[-1] == (kite_calcs.ALERTS_PATH, "primary")


def test_kite_calcs_account_both_is_each_account_side_by_side():
    http, _ = _http()
    both = http.get(kite_calcs.CHARGES_ROUTE, params={"account": "both"}).json()
    assert [(b["account"]["id"], b["kite_total"]) for b in both["accounts"]] == [("primary", 20.0), ("second", 669.24)]
    alerts = http.get(kite_calcs.ALERTS_ROUTE, params={"account": "both"}).json()
    assert [len(b["rows"]) for b in alerts["accounts"]] == [1, 2]
    assert http.get(kite_calcs.CHARGES_ROUTE, params={"account": "zz"}).status_code == 422

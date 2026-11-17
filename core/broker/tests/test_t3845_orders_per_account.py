"""T-3845 (17 Nov 2026): the order book and an order's history were read only on Account A's key (/kite/orders returned
0 rows while the main account B placed 15 orders). Now ``?account=`` reads that registered account's own order book and
history on its own key and Kite budget, each row tagged with its account; no account: the primary's, as before.
GET only (fake Kite, SIMULATED credentials); nothing places, modifies or cancels an order."""
from __future__ import annotations

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from shared.contracts import kite_session
from shared.contracts.kite_session import KiteAccount
from src.controllers import broker_controller
from src.services import broker_positions as bp

ROLES = (KiteAccount("primary", "Account A", "tracked"), KiteAccount("second", "Account B (main)", "book"))
ORDER = {"order_id": "1234567890123456789", "status": "COMPLETE", "exchange": "NFO", "tradingsymbol": "NIFTY26NOV25000CE",
         "transaction_type": "BUY", "order_type": "LIMIT", "product": "NRML", "quantity": 75, "filled_quantity": 75,
         "price": 120.5, "order_timestamp": "2026-11-17 10:05:40", "account_id": "PRIVATE_ACC"}


@pytest.fixture
def kite(monkeypatch):
    monkeypatch.setattr(kite_session, "ACCOUNTS", ROLES)
    asked, waits = [], []

    def headers(account=None):
        return {"Authorization": f"token SIM:{account or 'primary'}"}

    def respond(request):
        asked.append((request.method, request.url.path, request.headers["Authorization"]))
        return httpx.Response(200, json={"status": "success", "data": [ORDER]})
    monkeypatch.setattr(bp, "_headers", headers)
    monkeypatch.setattr(bp, "_kite_wait", lambda family, account=None: waits.append((family, account)))
    monkeypatch.setattr(bp, "kite_client", lambda: httpx.Client(transport=httpx.MockTransport(respond)))
    app = FastAPI()
    app.include_router(broker_controller.router)
    return TestClient(app), asked, waits


def test_t3845_the_main_accounts_order_book_is_read_on_its_own_key_and_tagged(kite):
    client, asked, waits = kite
    body = client.get("/kite/orders?account=second").json()
    assert body["account"] == "second" and body["items"][0]["account_id"] == "second"
    assert "PRIVATE" not in str(body)
    assert asked == [("GET", "/orders", "token SIM:second")]               # old code: always A's key
    assert [account for _, account in waits] == ["second"]                # B's own Kite budget


def test_t3845_an_order_history_of_the_main_account_is_read_on_its_key(kite):
    client, asked, _ = kite
    body = client.get("/kite/orders/history?order_id=1234567890123456789&account=second").json()
    assert body["account"] == "second" and body["items"][0]["account_id"] == "second"
    assert asked == [("GET", "/orders/1234567890123456789", "token SIM:second")]


def test_t3845_no_account_is_the_primary_as_before_and_an_unknown_one_is_refused(kite):
    client, asked, _ = kite
    body = client.get("/kite/orders").json()
    assert "account" not in body and "account_id" not in body["items"][0]
    assert asked == [("GET", "/orders", "token SIM:primary")]
    assert client.get("/kite/orders?account=zzz").status_code == 404

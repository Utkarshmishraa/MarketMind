"""T-3846 (17 Nov 2026): GET /kite/gtts read only Account A's triggers. Now ``?account=`` reads that registered account's
own GTT triggers on its own key and Kite budget (items tagged with its account_id); no account: the primary's, as
before. GET only (fake Kite, SIMULATED credentials); no GTT is created, changed or deleted."""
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
TRIGGER = {"id": 9, "status": "active", "type": "single", "user_id": "PRIVATE_SYNTHETIC",
           "condition": {"exchange": "NFO", "tradingsymbol": "SBIN26NOVFUT", "trigger_values": [775]},
           "orders": [{"exchange": "NFO", "tradingsymbol": "SBIN26NOVFUT", "transaction_type": "SELL",
                       "product": "NRML", "quantity": 750, "price": 774}]}


@pytest.fixture
def kite(monkeypatch):
    monkeypatch.setattr(kite_session, "ACCOUNTS", ROLES)
    asked, waits = [], []

    def respond(request):
        asked.append((request.method, request.url.path, request.headers["Authorization"]))
        return httpx.Response(200, json={"status": "success", "data": [TRIGGER]})
    monkeypatch.setattr(bp, "_headers", lambda account=None: {"Authorization": f"token SIM:{account or 'primary'}"})
    monkeypatch.setattr(bp, "_kite_wait", lambda family, account=None: waits.append(account))
    monkeypatch.setattr(bp, "kite_client", lambda: httpx.Client(transport=httpx.MockTransport(respond)))
    app = FastAPI()
    app.include_router(broker_controller.router)
    return TestClient(app), asked, waits


def test_t3846_the_main_accounts_triggers_are_read_on_its_own_key_and_tagged(kite):
    client, asked, waits = kite
    body = client.get("/kite/gtts?account=second").json()
    assert body["account"] == "second" and body["items"][0]["account_id"] == "second"
    assert "PRIVATE" not in str(body)
    assert asked == [("GET", "/gtt/triggers", "token SIM:second")] and waits == ["second"]   # old code: A's key


def test_t3846_no_account_is_the_primary_as_before(kite):
    client, asked, _ = kite
    body = client.get("/kite/gtts").json()
    assert "account" not in body and "account_id" not in body["items"][0]
    assert asked == [("GET", "/gtt/triggers", "token SIM:primary")]
    assert client.get("/kite/gtts?account=zzz").status_code == 404

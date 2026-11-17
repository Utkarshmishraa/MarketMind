"""T-3847 (17 Nov 2026, both Kite accounts, read-only check): hedges for holdings and the holding carry used Account A's
holdings while the main book is Account B.

Old code: the hedge read called PersonalTracker._read_holdings(client) with no account (the primary's, Account A's: 1
holding) and matched it against the book's (B's) option legs, unlabelled; the holding carry priced only rows WITHOUT an
account (A's), so B's delivery sale from holdings got no carry. Fails on the old code: the hedge read never asks
``?account=second`` and names no account; B's sale has no carry. Every value is SIMULATED (fake broker answers on an
httpx MockTransport, fixed account registry of this repository: primary = Account A tracked, second = Account B the
book); no Kite, no orders."""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from shared.contracts import kite_session
from shared.observability.sqlite_pool import close_thread
from trades import delivery
from trades.holdings_hedges import HEDGE_READ_PATH, hedge_read, hedge_read_router
from trades.personal_trades import PersonalConfig, PersonalTracker
from trades.storage import TradeRepository

NOW = datetime(2026, 11, 17, 6, 0, tzinfo=timezone.utc)
A, B = "primary", "second"

# SIMULATED holdings per account: A holds SHIPWAVES; B holds COCHINSHIP and SBIN (and sold 10 SBIN today)
HOLDINGS = {A: [{"symbol": "SHIPWAVES", "exchange": "NSE", "quantity": 500.0, "soldQuantity": 0.0, "avgPrice": 30.0,
                 "ltp": 31.0}],
            B: [{"symbol": "COCHINSHIP", "exchange": "NSE", "quantity": 100.0, "soldQuantity": 0.0, "avgPrice": 1500.0,
                 "ltp": 1700.0},
                {"symbol": "SBIN", "exchange": "NSE", "quantity": 0.0, "soldQuantity": 10.0, "avgPrice": 800.0,
                 "ltp": 950.0}]}


ROLES = (kite_session.KiteAccount(A, "Account A", "tracked"), kite_session.KiteAccount(B, "Account B (main)", "book"))


@pytest.fixture(autouse=True)
def _registry_and_pool(monkeypatch):
    monkeypatch.setattr(kite_session, "ACCOUNTS", ROLES)   # the owner's registry: A tracked, B the main book
    yield
    close_thread()


def _put(pid, root, qty, account=None):
    row = {"id": pid, "status": "OPEN", "kind": "OPTION", "underlying": root, "tradingsymbol": f"{root}26NOV1400PE",
           "side": "BUY", "quantity": qty, "strike": 1400.0, "option_type": "PE"}
    return {**row, "account": {"id": account, "label": "Account A", "role": "tracked"}} if account else row


class Broker:
    """The broker's GET /zerodha/holdings per ``?account=`` (none = the primary's), recording each account asked."""

    def __init__(self):
        self.asked: list[str] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        if request.url.path != delivery.HOLDINGS_PATH:
            return httpx.Response(404)
        account = request.url.params.get("account") or A
        self.asked.append(account)
        return httpx.Response(200, json=HOLDINGS[account])


class Tracker:
    """The two things the hedge read uses of the Tracker: its holdings read (the real mixin's, on the fake broker) and
    its open positions view (A's put on COCHINSHIP, B's put on COCHINSHIP 100 = covers B's holding)."""

    def __init__(self, items):
        self.real = PersonalTracker.__new__(PersonalTracker)
        self.broker = Broker()
        self.real.cfg, self.real.transport = PersonalConfig(), httpx.MockTransport(self.broker.handler)
        self.items = items

    async def _read_holdings(self, client, account=None):
        async with httpx.AsyncClient(transport=self.real.transport) as own:
            return await PersonalTracker._read_holdings(self.real, own, account)

    def positions(self):
        return {"items": self.items}


def _http(items):
    tracker = Tracker(items)
    app = FastAPI()
    app.include_router(hedge_read_router(tracker))
    return TestClient(app), tracker


def test_holdings_hedge_read_with_b_as_book_reads_b_holdings_and_b_legs_each_labelled():
    # A's put does NOT protect B's COCHINSHIP; B's own put of 100 does
    http, tracker = _http([_put("a1", "SHIPWAVES", 500, account=A), _put("b1", "COCHINSHIP", 100)])
    body = http.get(HEDGE_READ_PATH).json()
    assert tracker.broker.asked == [B]                                       # old code: [primary] (Account A's)
    assert body["state"] == "OK" and body["account"]["id"] == B and body["account"]["label"] == "Account B (main)"
    by = {h["symbol"]: h for h in body["holdings"]}
    assert set(by) == {"COCHINSHIP"}                                         # SBIN: 0 held, nothing to hedge
    assert by["COCHINSHIP"]["hedged"] is True and by["COCHINSHIP"]["account"]["id"] == B
    # Account A asked by name: A's holding with A's own put (B's legs never count for A)
    a = http.get(HEDGE_READ_PATH, params={"account": "a"}).json()
    assert tracker.broker.asked[-1] == A and a["account"]["id"] == A
    assert [(h["symbol"], h["hedged"]) for h in a["holdings"]] == [("SHIPWAVES", True)]


def test_holdings_hedge_read_both_is_each_account_side_by_side_never_mixed():
    http, tracker = _http([_put("b1", "SHIPWAVES", 500)])                    # B's put on a share only A holds
    body = http.get(HEDGE_READ_PATH, params={"account": "both"}).json()
    assert sorted(tracker.broker.asked) == [A, B]
    blocks = {b["account"]["id"]: b for b in body["accounts"]}
    assert body["state"] == "OK" and set(blocks) == {A, B}
    assert blocks[A]["holdings"][0]["hedged"] is False                       # B's leg never protects A's holding
    assert http.get(HEDGE_READ_PATH, params={"account": "zz"}).status_code == 422


def test_holdings_hedge_failed_read_names_the_account():
    out = hedge_read(None, [], NOW, "HTTP 503", account=B)
    assert out["state"] == "NOT_READ" and out["reason"].startswith("Account B (main): holdings were not read")


def _carry_body():
    """B sold 10 SBIN from holdings today (a CNC delivery row of Account B: overnight 10, now 0)."""
    row = {"tradingsymbol": "SBIN", "exchange": "NSE", "product": "CNC", "kind": "EQUITY", "quantity": 0,
           "overnight_quantity": 10, "account_id": B}
    return {"net": [row]}


def test_holding_carry_of_a_b_sale_is_priced_from_b_holding(tmp_path):
    repo = TradeRepository(tmp_path / "tracker.sqlite3")
    repo.initialize()
    broker = Broker()
    tracker = PersonalTracker(repo, PersonalConfig(), transport=httpx.MockTransport(broker.handler))

    async def go():
        async with tracker._client() as client:
            return await tracker._holding_carries(client, _carry_body())
    carries = asyncio.run(go())
    assert broker.asked == [B]                                               # old code: no read, no carry for B
    (key, carry), = carries.items()
    assert key == f"{B}|NSE|SBIN|CNC"
    assert carry["quantity"] == 10 and carry["price"] == 800.0 and carry["reason"] is None

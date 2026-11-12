"""T-3393: GET /api/kite/charges/today on market-data: the day's fills priced by Kite's contract-note CALCULATION
(``POST /charges/orders``) and by THE modelled formula (option_charges), compared per part.

Old code: no such route (404) and no Kite charges calculation; costs were modelled only. SIMULATED Kite (a fake async
client) answering GET /trades and POST /charges/orders; no network, no credentials beyond fixture strings. The safety
part: the only Kite requests are the /trades read and one POST to /charges/orders; nothing of Kite's error text leaks."""
from __future__ import annotations

from datetime import date

import httpx
import pytest
from fastapi.testclient import TestClient

import option_charges
from market_data import kite as kite_module
from market_data import kite_charges as kc
from market_data.kite import KiteClient

FILLS = [   # SIMULATED: one option buy filled in two pieces, one future sell, one unknown segment (MCX)
    {"order_id": "A1", "trade_id": "1", "exchange": "NFO", "tradingsymbol": "NIFTY26NOV24000CE", "product": "NRML",
     "transaction_type": "BUY", "quantity": 50, "average_price": 100.0, "fill_timestamp": "2026-11-12 10:01:00"},
    {"order_id": "A1", "trade_id": "2", "exchange": "NFO", "tradingsymbol": "NIFTY26NOV24000CE", "product": "NRML",
     "transaction_type": "BUY", "quantity": 25, "average_price": 106.0, "fill_timestamp": "2026-11-12 10:01:01"},
    {"order_id": "B2", "trade_id": "3", "exchange": "NFO", "tradingsymbol": "NIFTY26NOVFUT", "product": "NRML",
     "transaction_type": "SELL", "quantity": 75, "average_price": 24100.0, "fill_timestamp": "2026-11-12 11:00:00"},
    {"order_id": "C3", "trade_id": "4", "exchange": "MCX", "tradingsymbol": "GOLDM26DECFUT", "product": "NRML",
     "transaction_type": "BUY", "quantity": 1, "average_price": 76000.0, "fill_timestamp": "2026-11-12 12:00:00"}]


def kite_charges_row(order: dict, total: float) -> dict:
    return {"transaction_type": order["transaction_type"], "tradingsymbol": order["tradingsymbol"],
            "exchange": order["exchange"], "variety": "regular", "product": order["product"], "order_type": "MARKET",
            "quantity": order["quantity"], "price": 0,
            "charges": {"transaction_tax": 1.0, "transaction_tax_type": "stt", "exchange_turnover_charge": 2.0,
                        "sebi_turnover_charge": 0.1, "brokerage": 20.0, "stamp_duty": 0.5,
                        "gst": {"igst": 4.0, "cgst": 0, "sgst": 0, "total": 4.0}, "total": total}}


class Kite:
    """SIMULATED Kite: GET /trades -> FILLS; POST /charges/orders -> one charges row per order sent."""

    def __init__(self, status=200):
        self.status, self.calls = status, []

    async def get(self, url, params=None, headers=None):
        path = url.split("api.kite.trade", 1)[-1]
        self.calls.append(("GET", path, None))
        return httpx.Response(200, json={"status": "success", "data": FILLS})

    async def post(self, url, json=None, headers=None):
        path = url.split("api.kite.trade", 1)[-1]
        self.calls.append(("POST", path, json))
        if self.status != 200:
            return httpx.Response(self.status, json={"status": "error", "message": "secret-upstream",
                                                     "error_type": "InputException"})
        return httpx.Response(200, json={"status": "success", "data": [kite_charges_row(o, 27.6) for o in json]})


@pytest.fixture
def http(monkeypatch, tmp_path):
    import kite_limiter
    import market_data.api as insight_api
    from market_data.chain import InsightData
    from market_data.snapshots import SnapshotStore

    async def acquire(family, account=None):
        return None
    monkeypatch.setattr(kite_limiter, "acquire", acquire)
    monkeypatch.setattr(kite_module, "read_session_credentials", lambda *a, **k: ("key", "token"))
    kc.clear_cache()

    def make(kite):
        app = insight_api.create_app(data=InsightData(KiteClient(tmp_path, client=kite), ttl=0),
                                     store=SnapshotStore(tmp_path / "s.db"), record=False)
        return TestClient(app)
    yield make
    kc.clear_cache()


def test_fills_are_grouped_per_order_with_a_weighted_price():
    orders = kc.orders_from_fills(FILLS)
    assert [(o["order_id"], o["quantity"], o["average_price"]) for o in orders] == [
        ("A1", 75, 102.0), ("B2", 75, 24100.0), ("C3", 1, 76000.0)]


def test_today_report_prices_by_kite_and_by_the_model(http):
    kite = Kite()
    response = http(kite).get("/api/kite/charges/today")
    assert response.status_code == 200, response.text                  # old code: 404 (no route)
    body = response.json()
    assert [(m, p) for m, p, _ in kite.calls] == [("GET", "/trades"), ("POST", "/charges/orders")]
    sent = kite.calls[1][2]
    assert sent[0] == {"order_id": "A1", "exchange": "NFO", "tradingsymbol": "NIFTY26NOV24000CE",
                       "transaction_type": "BUY", "variety": "regular", "product": "NRML", "order_type": "MARKET",
                       "quantity": 75, "average_price": 102.0}                  # no private keys reach Kite
    rows = {r["tradingsymbol"]: r for r in body["orders"]}
    costs = option_charges.load_costs()
    dated, _ = option_charges.schedule_for(costs, date(2026, 11, 12))
    model = option_charges.charges(75 * 102.0, 0.0, dated, 1, "NFO", "NIFTY26NOV24000CE")
    option = rows["NIFTY26NOV24000CE"]
    assert option["status"] == "OK" and option["model"]["total"] == model["total"]
    assert option["kite"]["gst"] == 4.0 and option["kite"]["total"] == 27.6
    assert option["diff"]["total"] == round(model["total"] - 27.6, 2)
    assert option["model"]["exchange"] == round(model["exchange"] + model["ipft"], 2)
    assert rows["NIFTY26NOVFUT"]["status"] == "OK" and rows["NIFTY26NOVFUT"]["model"]["stt"] > 0
    assert rows["GOLDM26DECFUT"]["status"] == kc.UNMODELLED                # never priced as 0
    summary = body["summary"]
    assert summary["priced"] == 2 and summary["unmodelled"] == 1 and summary["kite_total"] == 55.2
    assert body["source"] == "KITE_CHARGES_CALCULATION"


def test_kite_refusal_is_a_fixed_code(http):
    response = http(Kite(status=400)).get("/api/kite/charges/today")
    assert response.status_code == 503 and response.json() == {"detail": kc.UNAVAILABLE}
    assert "secret-upstream" not in response.text


def test_an_answer_that_does_not_match_the_order_is_unmatched():
    orders = kc.orders_from_fills(FILLS[:1])
    wrong = kite_charges_row({**orders[0], "quantity": 1}, 10.0)
    out = kc.compare(orders, [wrong], option_charges.load_costs())
    assert out["orders"][0]["status"] == "UNMATCHED" and out["summary"]["kite_total"] == 0

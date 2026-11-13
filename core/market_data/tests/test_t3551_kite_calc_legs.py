"""T-3551 (owner 14 Nov 2026: "make sure we utilise kite api for whatever use its available ... margin calculation and
all those"): market-data's Kite CALCULATIONS for a strategy's legs.

Fails on the old code: (1) GET /api/kite/charges/legs did not exist (404): a strategy's per-leg costs could not come from
Kite's virtual contract note (POST /charges/orders), only the modelled formula; (2) the basket margin refused a single
leg and any basket over 4 legs (422), so a single-leg strategy and an account of more than 4 open legs had no Kite margin.

Request shapes per Kite Connect v3 "Margin calculation" (https://kite.trade/docs/connect/v3/margins/, retrieved
2026-11-14): a JSON list of order objects; for charges ``order_id`` "can be any random string to calculate charges for an
imaginary order" and ``average_price`` "should be non-zero". SIMULATED Kite (a fake async client), a SIMULATED session,
no network, no Docker. The safety part: the only Kite requests are the calculation POSTs, on the shared limiter's
``other`` family, with the service token required; a Kite failure is a labelled MODELLED answer, never a 0."""
from __future__ import annotations

import httpx
import pytest
from fastapi.testclient import TestClient

from market_data import basket_margin as bm
from market_data import kite as kite_module
from market_data import kite_charges as kc
from market_data import kite_switches
from market_data.kite import KiteClient
from shared.contracts.kite_api_catalogue import CALCULATION_LEGS
from shared.contracts.market_data_client import CHARGES_LEGS_PATH
from shared.observability import service_token

LEGS = ["NFO:NIFTY26NOV24000CE:BUY:75:NRML:120.5", "NFO:NIFTY26NOV24200CE:SELL:75:NRML:60"]


def charges_row(order: dict, total: float) -> dict:
    return {"transaction_type": order["transaction_type"], "tradingsymbol": order["tradingsymbol"],
            "exchange": order["exchange"], "variety": "regular", "product": order["product"], "order_type": "MARKET",
            "quantity": order["quantity"], "price": 0,
            "charges": {"transaction_tax": 1.0, "transaction_tax_type": "stt", "exchange_turnover_charge": 2.0,
                        "sebi_turnover_charge": 0.1, "brokerage": 20.0, "stamp_duty": 0.5,
                        "gst": {"igst": 4.0, "cgst": 0, "sgst": 0, "total": 4.0}, "total": total}}


class Kite:
    """SIMULATED Kite: POST /charges/orders -> one row per order; POST /margins/basket -> a basket answer."""

    def __init__(self, status=200):
        self.status, self.calls = status, []

    async def get(self, url, params=None, headers=None):   # pragma: no cover - the calculations never GET
        raise AssertionError("no GET expected")

    async def post(self, url, json=None, headers=None):
        self.calls.append((url.split("api.kite.trade", 1)[-1], json, headers))
        if self.status != 200:
            return httpx.Response(self.status, json={"status": "error", "message": "secret-upstream",
                                                     "error_type": "InputException"})
        if url.split("api.kite.trade", 1)[-1].startswith("/charges/orders"):
            return httpx.Response(200, json={"status": "success", "data": [charges_row(o, 27.6) for o in json]})
        total = 50000.0 * len(json)
        return httpx.Response(200, json={"status": "success", "data": {
            "initial": {"total": total}, "final": {"total": total},
            "orders": [{"tradingsymbol": o["tradingsymbol"], "total": 50000.0} for o in json]}})


@pytest.fixture
def http(monkeypatch, tmp_path):
    import kite_limiter
    import market_data.api as insight_api
    from market_data.chain import InsightData
    from market_data.snapshots import SnapshotStore

    families: list[str] = []

    async def acquire(family, account=None):
        families.append(family)
    monkeypatch.setattr(kite_limiter, "acquire", acquire)
    monkeypatch.setattr(kite_module, "read_session_credentials", lambda *a, **k: ("key", "token"))
    switched_off: set[str] = set()

    async def off(row_id, **_):
        return row_id in switched_off
    monkeypatch.setattr(kite_switches, "off", off)
    kc.clear_cache()
    bm.clear_cache()

    def make(kite):
        app = insight_api.create_app(data=InsightData(KiteClient(tmp_path, client=kite), ttl=0),
                                     store=SnapshotStore(tmp_path / "s.db"), record=False)
        client = TestClient(app)
        client.families, client.switched_off = families, switched_off
        return client
    yield make
    kc.clear_cache()
    bm.clear_cache()


# ── charges of hypothetical legs (POST /charges/orders) ──
def test_the_route_is_where_its_callers_ask():
    assert kc.LEGS_ROUTE == CHARGES_LEGS_PATH


def test_strategy_legs_are_priced_by_kites_contract_note(http):
    kite = Kite()
    client = http(kite)
    response = client.get(CHARGES_LEGS_PATH, params={"leg": LEGS})
    assert response.status_code == 200, response.text                       # old code: 404 (no route)
    body = response.json()
    [(path, sent, headers)] = kite.calls
    assert path == "/charges/orders" and headers["X-Kite-Version"] == "3"
    assert sent == [                                                         # Kite's documented body; no private keys
        {"order_id": "mm-calc-1", "exchange": "NFO", "tradingsymbol": "NIFTY26NOV24000CE", "transaction_type": "BUY",
         "variety": "regular", "product": "NRML", "order_type": "MARKET", "quantity": 75, "average_price": 120.5},
        {"order_id": "mm-calc-2", "exchange": "NFO", "tradingsymbol": "NIFTY26NOV24200CE", "transaction_type": "SELL",
         "variety": "regular", "product": "NRML", "order_type": "MARKET", "quantity": 75, "average_price": 60.0}]
    assert client.families == ["other"]                                      # the shared limiter, family "other"
    assert body["source"] == kc.SOURCE and body["kite_state"] == "OK"
    assert [r["status"] for r in body["orders"]] == ["OK", "OK"]
    assert body["summary"]["kite_total"] == 55.2 and body["summary"]["model_total"] > 0
    assert "entry side" in body["basis"]
    client.get(CHARGES_LEGS_PATH, params={"leg": LEGS})
    assert len(kite.calls) == 1                                              # a kept answer: one Kite call


@pytest.mark.parametrize("status", [400, 500])
def test_kite_failure_is_modelled_and_labelled_never_zero(http, status):
    response = http(Kite(status=status)).get(CHARGES_LEGS_PATH, params={"leg": LEGS})
    assert response.status_code == 200
    body = response.json()
    assert body["source"] == kc.MODEL_SOURCE and body["kite_state"] == kc.UNAVAILABLE
    assert body["summary"]["kite_total"] is None and body["summary"]["model_total"] > 0
    assert [r["status"] for r in body["orders"]] == ["MODELLED", "MODELLED"]
    assert "not read" in body["basis"] and "secret-upstream" not in response.text


def test_a_leg_the_model_cannot_price_is_unmodelled_not_zero(http):
    body = http(Kite(status=500)).get(CHARGES_LEGS_PATH, params={"leg": ["MCX:GOLDM26DECFUT:BUY:1:NRML:76000"]}).json()
    assert body["orders"][0]["status"] == kc.UNMODELLED and body["summary"]["model_total"] is None


def test_not_logged_in_and_switched_off_never_reach_kite(http, monkeypatch):
    kite = Kite()
    client = http(kite)
    monkeypatch.setattr(kite_module, "read_session_credentials", lambda *a, **k: (None, None))
    body = client.get(CHARGES_LEGS_PATH, params={"leg": LEGS}).json()
    assert body["kite_state"] == "KITE_NOT_CONFIGURED" and body["source"] == kc.MODEL_SOURCE
    kc.clear_cache()
    client.switched_off.add("charges")
    body = client.get(CHARGES_LEGS_PATH, params={"leg": LEGS}).json()
    assert body["kite_state"] == "KITE_READ_SWITCHED_OFF" and body["source"] == kc.MODEL_SOURCE
    assert kite.calls == []


@pytest.mark.parametrize("legs", [["NFO:NIFTY26NOV24000CE:BUY:75:NRML"],            # no price
                                  ["NFO:NIFTY26NOV24000CE:BUY:75:NRML:0"],          # Kite: "should be non-zero"
                                  ["NFO:NIFTY26NOV24000CE:HOLD:75:NRML:10"],
                                  ["NFO:X:BUY:75:NRML:10"] * (CALCULATION_LEGS[1] + 1)])
def test_a_bad_leg_is_refused_before_kite(http, legs):
    kite = Kite()
    assert http(kite).get(CHARGES_LEGS_PATH, params={"leg": legs}).status_code == 422
    assert kite.calls == []


def test_the_charges_route_needs_the_service_token(http):
    kite = Kite()
    client = http(kite)
    client.headers.pop(service_token.HEADER, None)
    assert client.get(CHARGES_LEGS_PATH, params={"leg": LEGS}).status_code == 401
    assert client.get(CHARGES_LEGS_PATH, params={"leg": LEGS},
                      headers={service_token.HEADER: "wrong"}).status_code == 401
    assert kite.calls == []


# ── basket margin for one leg and for a whole book ──
def test_one_leg_basket_margin_is_read(http):
    kite = Kite()
    response = http(kite).get("/api/kite/basket-margin", params={"leg": LEGS[:1], "consider_positions": "false"})
    assert response.status_code == 200, response.text                       # old code: 422 (2 to 4 legs only)
    assert response.json()["final"] == 50000.0
    [(path, sent, _)] = kite.calls
    assert path == "/margins/basket?consider_positions=false&mode=compact" and len(sent) == 1


def test_a_book_of_more_than_four_legs_is_one_basket(http):
    kite = Kite()
    legs = [f"NFO:NIFTY26NOV{24000 + 100 * i}CE:BUY:75:NRML" for i in range(7)]
    response = http(kite).get("/api/kite/basket-margin", params={"leg": legs, "consider_positions": "false"})
    assert response.status_code == 200, response.text                       # old code: 422
    assert len(kite.calls) == 1 and len(kite.calls[0][1]) == 7
    too_many = [legs[0]] * (CALCULATION_LEGS[1] + 1)
    assert http(Kite()).get("/api/kite/basket-margin", params={"leg": too_many}).status_code == 422


def test_basket_margin_failure_is_unavailable_never_zero(http):
    response = http(Kite(status=500)).get("/api/kite/basket-margin", params={"leg": LEGS[:1]})
    assert response.status_code == 503 and response.json() == {"detail": bm.UNAVAILABLE}

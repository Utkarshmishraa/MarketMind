"""T-2509 / T-2518 (owner 31 Oct 2026): GET /api/kite/order-margin on market-data, Kite's order-margin CALCULATION for
one contract.

Old code: market-data had no such route (404) and no market_data.order_margin; the calculation ran in the broker
service (GET /kite/order-margin) under its T-1520 gateway exception. Now it goes through market-data's Kite
client: the session file, the rejected-token memory, the endpoint-class queue and the shared limiter. SIMULATED Kite
(a fake async client), no network, no credentials beyond fixture strings. The safety part: the only Kite request the
route can make is one POST to /margins/orders (the approved calculation); no order path is reachable and nothing of
Kite's body leaks."""
from __future__ import annotations

import asyncio
import json
import re
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from market_data import kite as kite_module
from market_data import order_margin as om
from market_data.kite import KiteClient

SECRET = 424242.42   # appears only in fields that must be dropped
ROW = {"type": "equity", "tradingsymbol": "NIFTY26NOV24000PE", "exchange": "NFO", "span": 98000.5, "exposure": 21000.0,
       "option_premium": 0, "additional": SECRET, "bo": 0, "cash": 0, "var": 0,
       "pnl": {"realised": SECRET, "unrealised": 0}, "leverage": 1, "charges": {"total": SECRET}, "total": 119000.5}
QUERY = {"exchange": "NFO", "tradingsymbol": "NIFTY26NOV24000PE", "side": "SELL", "quantity": 75, "product": "NRML",
         "price": 120.5}
OK_BODY = {"status": "success", "data": [ROW]}


class Kite:
    """SIMULATED Kite: answers POST /margins/orders with ``body`` (or ``status`` / ``raw`` / ``error``); records every
    request as (method, path, json body)."""

    def __init__(self, status=200, body=None, raw=None, error=None, error_type="InputException"):
        self.status, self.body, self.raw, self.error, self.error_type = status, body, raw, error, error_type
        self.calls = []

    def _answer(self, method, path):
        if self.error is not None:
            raise self.error
        if self.status != 200:
            return httpx.Response(self.status, json={"status": "error", "message": "secret-upstream",
                                                     "error_type": self.error_type})
        if self.raw is not None:
            return httpx.Response(200, text=self.raw)
        if method == "POST" and path == "/margins/orders":
            return httpx.Response(200, json=self.body if self.body is not None else OK_BODY)
        return httpx.Response(404)

    async def get(self, url, params=None, headers=None):
        path = url.split("api.kite.trade", 1)[-1]
        self.calls.append(("GET", path, None))
        return self._answer("GET", path)

    async def post(self, url, json=None, headers=None):
        path = url.split("api.kite.trade", 1)[-1]
        assert headers and headers["Authorization"] == "token key:token"   # the session file's credentials
        self.calls.append(("POST", path, json))
        return self._answer("POST", path)


@pytest.fixture
def waits(monkeypatch):
    import kite_limiter
    asked = []

    async def acquire(family):
        asked.append(family)
    monkeypatch.setattr(kite_limiter, "acquire", acquire)
    monkeypatch.setattr(kite_module, "read_session_credentials", lambda: ("key", "token"))
    om.clear_cache()
    yield asked
    om.clear_cache()


@pytest.fixture
def route(waits, tmp_path):
    import market_data.api as insight_api
    from market_data.chain import InsightData
    from market_data.snapshots import SnapshotStore

    def ask(kite=None, **params):
        kite = kite or Kite()
        client = KiteClient(tmp_path, client=kite)
        app = insight_api.create_app(data=InsightData(client, ttl=0), store=SnapshotStore(tmp_path / "s.db"),
                                     record=False)
        query = {k: v for k, v in {**QUERY, **params}.items() if v is not None}
        return TestClient(app).get("/api/kite/order-margin", params=query), kite, client
    return ask


def test_one_post_to_the_margin_calculation_and_four_numbers_back(route, waits):
    response, kite, client = route()
    assert response.status_code == 200, response.text       # old code: 404 (no market-data route)
    body = response.json()
    assert set(body) == {"total", "span", "exposure", "option_premium", "fetched_at", "source", "basis"}
    assert body["total"] == 119000.5 and body["span"] == 98000.5 and body["source"] == "KITE_ORDER_MARGINS"
    assert [(m, p) for m, p, _ in kite.calls] == [("POST", "/margins/orders")]
    assert kite.calls[0][2] == [{"exchange": "NFO", "tradingsymbol": "NIFTY26NOV24000PE", "transaction_type": "SELL",
                                 "variety": "regular", "product": "NRML", "order_type": "LIMIT", "quantity": 75,
                                 "price": 120.5, "trigger_price": 0}]
    assert str(SECRET) not in response.text and response.headers.get("cache-control") == "no-store"
    assert waits == ["other"] and client.queue_granted == {"other": 1}   # the gateway queue + shared limiter budget


def test_market_order_shape_when_no_price(route):
    _, kite, _ = route(price=None)
    assert kite.calls[0][2][0]["order_type"] == "MARKET" and kite.calls[0][2][0]["price"] == 0


@pytest.mark.parametrize("bad", [{"side": "SHORT"}, {"exchange": "XYZ"}, {"product": "BO"}, {"quantity": 0},
                                 {"tradingsymbol": "NIFTY;DROP"}, {"price": -1}])
def test_values_outside_kite_are_422_and_never_reach_kite(route, bad):
    response, kite, _ = route(**bad)
    assert response.status_code == 422 and kite.calls == []


def test_a_rejected_token_is_session_invalid_with_the_login_tag(route):
    response, _, client = route(Kite(status=403, error_type="TokenException"))
    assert response.status_code == 503 and response.json() == {"detail": "SESSION_INVALID"}
    assert response.headers.get("retry-after")
    assert client._rejected is not None                      # the shared rejected-token memory learnt it


def test_dev_pc_without_credentials_never_calls_kite(route, monkeypatch):
    monkeypatch.setattr(kite_module, "read_session_credentials", lambda: (None, None))
    response, kite, _ = route()
    assert response.status_code == 503 and response.json() == {"detail": "KITE_NOT_CONFIGURED"} and kite.calls == []


@pytest.mark.parametrize("kite_kwargs", [
    {"error": httpx.ReadTimeout("secret-timeout")}, {"status": 429}, {"status": 500}, {"status": 403},
    {"raw": "<html>secret</html>"}, {"body": {"status": "error", "message": "secret"}},
    {"body": {"status": "success", "data": []}}, {"body": {"status": "success", "data": [{"total": "119000"}]}},
])
def test_failures_are_one_fixed_code_with_no_upstream_text(route, kite_kwargs):
    response, _, _ = route(Kite(**kite_kwargs))
    assert response.status_code == 503 and response.json() == {"detail": "KITE_ORDER_MARGIN_UNAVAILABLE"}
    assert "secret" not in response.text


def test_cache_one_kite_call_per_order_shape_per_window(waits, tmp_path):
    kite, clock = Kite(), [0.0]
    client = KiteClient(tmp_path, client=kite)
    order = om.order_of("NFO", "NIFTY26NOV24000PE", "SELL", 75, "NRML", 120.5)
    asyncio.run(om.order_margin(client, order, now=lambda: clock[0]))
    clock[0] += om.CACHE_SECONDS - 0.1
    asyncio.run(om.order_margin(client, order, now=lambda: clock[0]))
    assert len(kite.calls) == 1
    asyncio.run(om.order_margin(client, om.order_of("NFO", "NIFTY26NOV24000PE", "SELL", 150, "NRML", 120.5),
                                now=lambda: clock[0]))
    assert len(kite.calls) == 2                               # another quantity is another calculation
    clock[0] += 0.2
    asyncio.run(om.order_margin(client, order, now=lambda: clock[0]))
    assert len(kite.calls) == 3


def test_log_carries_only_the_outcome_code(route, caplog):
    caplog.set_level("DEBUG")
    route()
    om.clear_cache()
    route(Kite(error=httpx.ConnectError("secret-connect")))
    ours = "\n".join(r.getMessage() for r in caplog.records if r.name == om.log.name)
    assert ours == "kite_order_margin status=OK\nkite_order_margin status=KITE_ORDER_MARGIN_UNAVAILABLE"
    for leaked in ("119000", "secret", "token key"):
        assert leaked not in caplog.text


def test_the_broker_route_is_gone():
    """T-2518: retire means delete: the broker service serves no margin calculation and keeps no copy of it."""
    broker = Path(om.__file__).resolve().parents[1] / "broker" / "src"
    assert not (broker / "services" / "order_margin_service.py").exists()
    assert "order-margin" not in (broker / "controllers" / "broker_controller.py").read_text(encoding="utf-8")


def test_no_order_mutation_is_reachable_from_the_route():
    """The module names no order mutation, sends no body to any order path and logs nothing of Kite's."""
    names = re.compile("|".join(["place" + "_order", "modify" + "_order", "cancel" + "_order", "exit" + "_order"]))
    service = Path(om.__file__).read_text(encoding="utf-8")
    assert not names.search(service)
    from market_data import kite_calculations as kc
    assert om.MARGIN_ORDERS == "/margins/orders" in kc.CALCULATIONS      # T-3393: sent by the one calculation sender
    assert kc.CALCULATIONS[om.MARGIN_ORDERS]["source"]["url"] == "https://kite.trade/docs/connect/v3/margins/"
    assert re.findall(r"client\.(\w+)\(", service) == []
    assert "print(" not in service and "response.text" not in service
    for line in service.splitlines():
        if re.search(r"\blog\.\w+\(", line):
            assert re.fullmatch(r'\s*log\.\w+\("kite_order_margin status=%s", (error\.code|OK)\)', line), line
    json.dumps(kc.CALCULATIONS)                              # the citation is plain data

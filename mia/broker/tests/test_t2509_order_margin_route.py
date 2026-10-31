"""T-2509 (owner 31 Oct 2026): GET /broker/kite/order-margin, Kite's order-margin CALCULATION for one contract.

Old code: no such route (404) and no Kite calculation anywhere. Mocked Kite (httpx.MockTransport), no network, no
credentials beyond fixture strings. The safety part: the only Kite request the route can make is one POST to
/margins/orders (the approved calculation); no order path is reachable and nothing of Kite's body leaks."""
import re
import sys
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

MIA_ROOT = Path(__file__).resolve().parents[2]
if str(MIA_ROOT) not in sys.path:
    sys.path.append(str(MIA_ROOT))

from src.controllers import broker_controller  # noqa: E402
from src.services import broker_positions as bp  # noqa: E402
from src.services import order_margin_service as oms  # noqa: E402

SECRET = 424242.42   # appears only in fields that must be dropped
ROW = {"type": "equity", "tradingsymbol": "NIFTY26NOV24000PE", "exchange": "NFO", "span": 98000.5, "exposure": 21000.0,
       "option_premium": 0, "additional": SECRET, "bo": 0, "cash": 0, "var": 0,
       "pnl": {"realised": SECRET, "unrealised": 0}, "leverage": 1, "charges": {"total": SECRET}, "total": 119000.5}
QUERY = {"exchange": "NFO", "tradingsymbol": "NIFTY26NOV24000PE", "side": "SELL", "quantity": 75, "product": "NRML",
         "price": 120.5}


@pytest.fixture(autouse=True)
def isolated(monkeypatch):
    monkeypatch.setattr(bp.kite_auth_service, "_read_env", lambda key: "fake")
    waits = []
    monkeypatch.setattr(bp, "_kite_wait", lambda family: waits.append(family))
    oms.clear_cache()
    yield waits
    oms.clear_cache()


def kite(status=200, body=None, raw=None, error=None, calls=None):
    def respond(request):
        if calls is not None:
            calls.append((request.method, request.url.path, request.content))
        if error is not None:
            raise error
        if status != 200:
            return httpx.Response(status, json={"status": "error", "message": "secret-upstream", "error_type": "X"})
        if raw is not None:
            return httpx.Response(200, text=raw)
        if request.method == "POST" and request.url.path == "/margins/orders":
            return httpx.Response(200, json=body if body is not None else {"status": "success", "data": [ROW]})
        return httpx.Response(404)
    return httpx.Client(transport=httpx.MockTransport(respond))


def route(monkeypatch, client=None, **params):
    if client is not None:
        monkeypatch.setattr(bp, "kite_client", lambda: client)
    app = FastAPI()
    app.include_router(broker_controller.router)
    query = {k: v for k, v in {**QUERY, **params}.items() if v is not None}
    return TestClient(app).get("/broker/kite/order-margin", params=query)


def test_one_post_to_the_margin_calculation_and_four_numbers_back(monkeypatch, isolated):
    calls = []
    response = route(monkeypatch, kite(calls=calls))
    assert response.status_code == 200, response.text       # old code: 404 (no route)
    body = response.json()
    assert set(body) == {"total", "span", "exposure", "option_premium", "fetched_at", "source", "basis"}
    assert body["total"] == 119000.5 and body["span"] == 98000.5 and body["source"] == "KITE_ORDER_MARGINS"
    assert [(m, p) for m, p, _ in calls] == [("POST", "/margins/orders")]
    import json
    sent = json.loads(calls[0][2])
    assert sent == [{"exchange": "NFO", "tradingsymbol": "NIFTY26NOV24000PE", "transaction_type": "SELL",
                     "variety": "regular", "product": "NRML", "order_type": "LIMIT", "quantity": 75, "price": 120.5,
                     "trigger_price": 0}]
    assert str(SECRET) not in response.text and response.headers.get("cache-control") == "no-store"
    assert isolated == ["other"]                             # the shared kite_limiter budget was asked first


def test_market_order_shape_when_no_price(monkeypatch):
    calls = []
    route(monkeypatch, kite(calls=calls), price=None)
    import json
    assert json.loads(calls[0][2])[0]["order_type"] == "MARKET"


@pytest.mark.parametrize("bad", [{"side": "SHORT"}, {"exchange": "XYZ"}, {"product": "BO"}, {"quantity": 0},
                                 {"tradingsymbol": "NIFTY;DROP"}, {"price": -1}])
def test_values_outside_kite_are_422_and_never_reach_kite(monkeypatch, bad):
    calls = []
    response = route(monkeypatch, kite(calls=calls), **bad)
    assert response.status_code == 422 and calls == []


def test_kite_403_is_session_invalid_with_the_login_tag(monkeypatch):
    response = route(monkeypatch, kite(status=403))
    assert response.status_code == 503 and response.json() == {"detail": "SESSION_INVALID"}
    assert response.headers.get("retry-after")


def test_dev_pc_without_credentials_never_calls_kite(monkeypatch):
    calls = []
    monkeypatch.setattr(bp.kite_auth_service, "_read_env", lambda key: "")
    response = route(monkeypatch, kite(calls=calls))
    assert response.status_code == 503 and response.json() == {"detail": "KITE_NOT_CONFIGURED"} and calls == []


@pytest.mark.parametrize("client_kwargs", [
    {"error": httpx.ReadTimeout("secret-timeout")}, {"status": 429}, {"status": 500}, {"raw": "<html>secret</html>"},
    {"body": {"status": "error", "message": "secret"}}, {"body": {"status": "success", "data": []}},
    {"body": {"status": "success", "data": [{"total": "119000"}]}},
])
def test_failures_are_one_fixed_code_with_no_upstream_text(monkeypatch, client_kwargs):
    response = route(monkeypatch, kite(**client_kwargs))
    assert response.status_code == 503 and response.json() == {"detail": "KITE_ORDER_MARGIN_UNAVAILABLE"}
    assert "secret" not in response.text


def test_cache_one_kite_call_per_order_shape_per_window():
    calls, clock = [], [0.0]
    client = kite(calls=calls)
    order = oms.order_of("NFO", "NIFTY26NOV24000PE", "SELL", 75, "NRML", 120.5)
    oms.order_margin(order, client, now=lambda: clock[0])
    clock[0] += oms.CACHE_SECONDS - 0.1
    oms.order_margin(order, client, now=lambda: clock[0])
    assert len(calls) == 1
    oms.order_margin(oms.order_of("NFO", "NIFTY26NOV24000PE", "SELL", 150, "NRML", 120.5), client,
                     now=lambda: clock[0])
    assert len(calls) == 2                                   # another quantity is another calculation
    clock[0] += 0.2
    oms.order_margin(order, client, now=lambda: clock[0])
    assert len(calls) == 3


def test_log_carries_only_the_outcome_code(monkeypatch, caplog):
    caplog.set_level("DEBUG")
    route(monkeypatch, kite())
    oms.clear_cache()
    route(monkeypatch, kite(error=httpx.ConnectError("secret-connect")))
    ours = "\n".join(r.getMessage() for r in caplog.records if r.name == oms.log.name)
    assert ours == "kite_order_margin status=OK\nkite_order_margin status=KITE_ORDER_MARGIN_UNAVAILABLE"
    for leaked in ("119000", "secret", "fake"):
        assert leaked not in caplog.text


def test_no_order_mutation_is_reachable_from_the_route():
    """The service and the route name no order mutation, send no body to any order path and log nothing of Kite's."""
    names = re.compile("|".join(["place" + "_order", "modify" + "_order", "cancel" + "_order", "exit" + "_order"]))
    service = Path(oms.__file__).read_text(encoding="utf-8")
    assert not names.search(service)
    assert oms.KITE_CALCULATION["path"] == "/margins/orders" and oms.KITE_CALCULATION["method"] == "POST"
    assert re.findall(r"client\.(\w+)\(", service) == ["post"]
    assert "print(" not in service and "response.text" not in service
    for line in service.splitlines():
        if re.search(r"\blog\.\w+\(", line):
            assert re.fullmatch(r'\s*log\.\w+\("kite_order_margin status=%s", (error\.code|OK)\)', line), line

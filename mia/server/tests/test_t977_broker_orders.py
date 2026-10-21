"""T-977: the order book and one order's history are GET-only reads with account fields dropped (fake Kite)."""
import httpx
import pytest

from src.services import broker_positions as bp

ORDER = {"order_id": "1234567890123456789", "exchange_order_id": "2000000000000001", "parent_order_id": None,
         "status": "CANCELLED", "exchange": "NFO", "tradingsymbol": "IEX26OCT107PE", "instrument_token": 99,
         "transaction_type": "SELL", "order_type": "LIMIT", "product": "NRML", "variety": "regular", "validity": "DAY",
         "quantity": 4350, "filled_quantity": 0, "pending_quantity": 0, "cancelled_quantity": 4350, "price": 2.1,
         "trigger_price": 0, "average_price": 0, "order_timestamp": "2026-10-16 12:05:40",
         "exchange_timestamp": "2026-10-16 12:05:40", "exchange_update_timestamp": "2026-10-16 12:06:50",
         "modified": False, "placed_by": "PRIVATE_SYNTHETIC", "guid": "PRIVATE_GUID", "account_id": "PRIVATE_ACC",
         "tag": "PRIVATE_TAG", "meta": {"x": "PRIVATE_META"}}


@pytest.fixture
def kite(monkeypatch):
    monkeypatch.setattr(bp, "_headers", lambda: {})
    monkeypatch.setattr(bp, "_kite_wait", lambda family: None)
    calls = []

    def respond(request):
        calls.append((request.method, request.url.path))
        return httpx.Response(200, json={"status": "success", "data": [ORDER]})
    return calls, httpx.Client(transport=httpx.MockTransport(respond))


def test_order_book_is_get_only_and_drops_account_fields(kite):
    calls, client = kite
    out = bp.orders(client)
    assert calls == [("GET", "/orders")]
    assert "PRIVATE" not in str(out)
    row = out["items"][0]
    assert row["order_id"] == ORDER["order_id"] and row["status"] == "CANCELLED"
    assert row["order_timestamp"] == "2026-10-16T12:05:40+05:30"
    assert row["price"] == 2.1 and row["quantity"] == 4350


def test_order_history_is_get_only_and_refuses_a_malformed_id(kite):
    calls, client = kite
    out = bp.order_history(ORDER["order_id"], client)
    assert calls == [("GET", f"/orders/{ORDER['order_id']}")]
    assert out["items"][0]["exchange_update_timestamp"] == "2026-10-16T12:06:50+05:30"
    for bad in ("../orders", "123/cancel", "", "12 3"):
        with pytest.raises(ValueError):
            bp.order_history(bad, client)
    assert len(calls) == 1   # nothing was sent for a malformed id


def test_history_route_takes_the_id_as_a_query_so_request_logs_never_carry_it(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from src.controllers import broker_controller
    seen = []
    monkeypatch.setattr(bp, "order_history", lambda oid: seen.append(oid) or {"status": "AVAILABLE", "items": []})
    app = FastAPI()
    app.include_router(broker_controller.router)
    client = TestClient(app)
    assert client.get("/broker/kite/orders/history", params={"order_id": "1234"}).status_code == 200
    assert seen == ["1234"]
    paths = {getattr(r, "path", "") for r in broker_controller.router.routes}
    assert "/broker/kite/orders/history" in paths and not any("{order_id}" in p for p in paths)


def test_malformed_order_book_fails_closed(monkeypatch):
    monkeypatch.setattr(bp, "_headers", lambda: {})
    monkeypatch.setattr(bp, "_kite_wait", lambda family: None)
    with httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, json={"status": "success", "data": {}}))) as c:
        with pytest.raises(bp.KiteUnavailable):
            bp.orders(c)

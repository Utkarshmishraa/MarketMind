"""T-400.1: read-only Kite margins route, minimised to five keys (review M6, M8). Mocked Kite, no network."""
import math
import re
import sys
from datetime import datetime
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

MIA_ROOT = Path(__file__).resolve().parents[4]  # market_observability lives at the MIA root
if str(MIA_ROOT) not in sys.path:
    sys.path.append(str(MIA_ROOT))

from src.controllers import broker_controller  # noqa: E402
from src.services import broker_positions as bp  # noqa: E402
from src.services import margins_service as ms  # noqa: E402

AI_ROOT = Path(__file__).resolve().parents[1]
KEYS = {"opening_balance", "live_balance", "collateral", "fetched_at", "source"}
SECRET_NUMBER = 987654.32   # appears only in fields that must be dropped

# Kite Connect v3 GET /user/margins/equity: every documented field, plus an unknown extra one.
FULL = {"enabled": True, "net": 99999.5,
        "available": {"adhoc_margin": 0, "cash": 245431.6, "opening_balance": 245431.6, "live_balance": 234567.25,
                      "collateral": 12000.0, "intraday_payin": 0},
        "utilised": {"debits": SECRET_NUMBER, "exposure": 0, "m2m_realised": 0, "m2m_unrealised": 0,
                     "option_premium": 0, "payout": 0, "span": 0, "holding_sales": 0, "turnover": 0,
                     "liquid_collateral": 0, "stock_collateral": 0, "delivery": 0},
        "unknown_extra": {"account": "AB1234"}}


@pytest.fixture(autouse=True)
def isolated(monkeypatch):
    monkeypatch.setattr(bp.kite_auth_service, "_read_env", lambda key: "fake")
    monkeypatch.setattr(bp, "_kite_wait", lambda family: None)
    ms.clear_cache()
    yield
    ms.clear_cache()


def kite(status=200, body=None, raw=None, error=None, calls=None):
    def respond(request):
        if calls is not None:
            calls.append((request.method, request.url.path))
        if error is not None:
            raise error
        if status != 200:
            return httpx.Response(status, json={"status": "error", "message": "Incorrect api_key or access_token",
                                                "error_type": "TokenException"})
        if raw is not None:
            return httpx.Response(200, text=raw)
        if request.url.path == "/user/margins/equity":
            return httpx.Response(200, json=body if body is not None else {"status": "success", "data": FULL})
        return httpx.Response(404)
    return httpx.Client(transport=httpx.MockTransport(respond))


def route(monkeypatch, client=None, headers=None):
    if client is not None:
        monkeypatch.setattr(ms, "_new_client", lambda: client)
    app = FastAPI()
    app.include_router(broker_controller.router)
    return TestClient(app).get("/broker/kite/margins", headers=headers or {})


def with_available(**fields):
    return {"status": "success", "data": {"available": fields, "utilised": {}}}


def test_full_body_gives_exactly_five_keys_and_get_only(monkeypatch):
    calls = []
    response = route(monkeypatch, kite(calls=calls))
    assert response.status_code == 200
    body = response.json()
    assert set(body) == KEYS
    assert body["opening_balance"] == 245431.6 and body["live_balance"] == 234567.25 and body["collateral"] == 12000.0
    assert body["source"] == "KITE_MARGINS"
    fetched = datetime.fromisoformat(body["fetched_at"])
    assert fetched.utcoffset().total_seconds() == 5.5 * 3600   # IST
    assert calls == [("GET", "/user/margins/equity")]
    assert str(SECRET_NUMBER) not in response.text and "AB1234" not in response.text and "99999.5" not in response.text
    assert response.headers.get("cache-control") == "no-store"


@pytest.mark.parametrize("bad", ["245431.6", "", True, False, None, float("nan"), float("inf"), float("-inf"),
                                 [1], {"v": 1}])
def test_invalid_values_become_null(bad):
    out = ms.normalise({"available": {"opening_balance": bad, "live_balance": bad, "collateral": bad}})
    assert set(out) == KEYS
    assert out["opening_balance"] is None and out["live_balance"] is None and out["collateral"] is None


def test_missing_fields_become_null_never_zero(monkeypatch):
    body = route(monkeypatch, kite(body=with_available(live_balance=100))).json()
    assert body["opening_balance"] is None and body["collateral"] is None and body["live_balance"] == 100.0


def test_nan_and_inf_in_the_json_body_become_null(monkeypatch):
    raw = '{"status":"success","data":{"available":{"opening_balance":NaN,"live_balance":Infinity,"collateral":0}}}'
    body = route(monkeypatch, kite(raw=raw)).json()
    assert body["opening_balance"] is None and body["live_balance"] is None and body["collateral"] == 0.0
    assert all(v is None or math.isfinite(v) for k, v in body.items() if k in {"opening_balance", "live_balance",
                                                                              "collateral"})


def test_kite_403_is_503_session_invalid(monkeypatch):
    response = route(monkeypatch, kite(status=403))
    assert response.status_code == 503 and response.json() == {"detail": "SESSION_INVALID"}


@pytest.mark.parametrize("client_kwargs", [
    {"error": httpx.ReadTimeout("secret-timeout-text token=abc")},
    {"error": httpx.ConnectError("secret-connect-text")},
    {"status": 500},
    {"status": 429},
    {"raw": "<html>secret-html-text</html>"},
    {"body": {"status": "error", "message": "secret-message-text"}},
    {"body": {"status": "success", "data": {"net": 1}}},   # no 'available' object
    {"body": {"status": "success", "data": {"available": "secret-shape-text"}}},
])
def test_failures_are_503_with_a_fixed_code_and_no_upstream_text(monkeypatch, client_kwargs):
    response = route(monkeypatch, kite(**client_kwargs))
    assert response.status_code == 503
    assert response.json() == {"detail": "KITE_MARGINS_UNAVAILABLE"}
    assert "secret" not in response.text and "token" not in response.text.lower()


def test_unconfigured_is_503_fixed_code(monkeypatch):
    monkeypatch.setattr(bp.kite_auth_service, "_read_env", lambda key: "")
    response = route(monkeypatch, kite())
    assert response.status_code == 503 and response.json() == {"detail": "KITE_NOT_CONFIGURED"}


@pytest.mark.parametrize("value", ["1", "0", "anything"])
def test_lan_gateway_marked_request_is_403_without_a_kite_call(monkeypatch, value):
    calls = []
    response = route(monkeypatch, kite(calls=calls), headers={"x-mia-lan-gateway": value})
    assert response.status_code == 403 and response.json() == {"detail": "LAN_ACCESS_REFUSED"}
    assert calls == []


def test_cache_one_upstream_call_per_ten_seconds():
    calls, clock = [], [1000.0]
    client = kite(calls=calls)
    first = ms.margins(client, now=lambda: clock[0])
    clock[0] += 9.9
    second = ms.margins(client, now=lambda: clock[0])
    assert len(calls) == 1 and first == second
    clock[0] += 0.2   # 10.1 s after the read
    ms.margins(client, now=lambda: clock[0])
    assert len(calls) == 2


def test_cache_errors_are_held_at_most_ten_seconds():
    calls, clock = [], [0.0]
    failing, working = kite(status=403, calls=calls), kite(calls=calls)
    with pytest.raises(ms.MarginsError) as first:
        ms.margins(failing, now=lambda: clock[0])
    assert first.value.code == "SESSION_INVALID"
    clock[0] += 5
    with pytest.raises(ms.MarginsError):
        ms.margins(working, now=lambda: clock[0])   # still inside the window: no second call
    assert len(calls) == 1
    clock[0] += 5.1
    assert ms.margins(working, now=lambda: clock[0])["opening_balance"] == 245431.6
    assert len(calls) == 2


def test_cached_answer_is_a_copy():
    value = ms.margins(kite())
    value["opening_balance"] = 0
    assert ms.margins(kite())["opening_balance"] == 245431.6


def test_log_carries_only_the_outcome_code(monkeypatch, caplog):
    caplog.set_level("DEBUG")
    route(monkeypatch, kite())
    ms.clear_cache()
    route(monkeypatch, kite(error=httpx.ReadTimeout("secret-timeout-text")))
    text = caplog.text
    assert "kite_margins_read status=OK" in text and "kite_margins_read status=KITE_MARGINS_UNAVAILABLE" in text
    for leaked in ("245431", "234567", "12000", "secret", "fake"):
        assert leaked not in text


def test_grep_no_order_calls_and_no_body_logging():
    order_calls = re.compile("|".join(["place" + "_order", "modify" + "_order", "cancel" + "_order"]))
    service = (AI_ROOT / "src/services/margins_service.py").read_text(encoding="utf-8")
    controller = (AI_ROOT / "src/controllers/broker_controller.py").read_text(encoding="utf-8")
    this_test = Path(__file__).read_text(encoding="utf-8")
    for text in (service, controller, this_test):
        assert not order_calls.search(text)
    for line in service.splitlines():
        if re.search(r"\blog\.\w+\(", line):
            assert re.fullmatch(r'\s*log\.\w+\("kite_margins_read status=%s", (error\.code|OK)\)', line), line
    assert "print(" not in service
    assert ".text" not in service and "response.json" not in service

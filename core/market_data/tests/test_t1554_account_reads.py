"""T-1554 / T-1555: the account reads and the Kite permission probe are served by market-data (the one Kite caller).

Old code: market-data had no account route; the Server read holdings, trades, orders, profile and margins and ran the
permission probe straight against Kite, and the Orchestrator loaded the shared limiter itself for the Kite-use card.
Now GET /api/account/<name> and /api/diagnostics/kite go through market-data's Kite client (its endpoint-class queues
and the shared limiter) and /health carries the limiter usage. SIMULATED Kite only; nothing is ordered."""
from __future__ import annotations

import httpx
import pytest
from fastapi.testclient import TestClient

from market_data import kite as kite_module
from market_data.kite import KiteClient
from shared.contracts import gateway_reads

HOLDINGS = [{"tradingsymbol": "SIMINFY", "quantity": 10, "average_price": 1500.0}]


def sim_service_token(monkeypatch, tmp_path) -> dict:
    """T-3497: a SIMULATED machine service token in a temp file; returns the header a stack service sends."""
    from shared.observability import service_token
    path = tmp_path / "service-token"
    path.write_text("sim-service-token", encoding="utf-8")
    monkeypatch.setenv(service_token.ENV, str(path))
    return {service_token.HEADER: "sim-service-token"}


class Kite:
    """SIMULATED Kite: one answer per path; records the paths asked."""

    def __init__(self, answers):
        self.answers, self.paths = answers, []

    async def get(self, url, params=None, headers=None):
        path = url.split("api.kite.trade", 1)[-1]
        self.paths.append(path)
        status, body = self.answers.get(path, (200, {"status": "success", "data": {}}))
        return httpx.Response(status, json=body)


@pytest.fixture
def app_with(monkeypatch, tmp_path):
    import market_data.api as insight_api
    import kite_limiter
    from market_data.chain import InsightData
    from market_data.snapshots import SnapshotStore

    async def no_wait(_family):
        return None
    monkeypatch.setattr(kite_limiter, "acquire", no_wait)
    # T-3408: /health reads every account key's use (usage_by_key), with market-data's per-key counters
    monkeypatch.setattr(kite_limiter, "usage_by_key", lambda extra=None: {"status": "OK", "families": {"quote": {"used": 3}}})
    monkeypatch.setattr(kite_module, "read_session_credentials", lambda: ("key", "token"))
    headers = sim_service_token(monkeypatch, tmp_path)   # T-3497: the account reads need the service token

    def make(answers):
        kite = Kite(answers)
        client = KiteClient(tmp_path, client=kite)
        app = insight_api.create_app(data=InsightData(client, ttl=0), store=SnapshotStore(tmp_path / "s.db"), record=False)
        return TestClient(app, headers=headers), kite, client
    return make


def test_holdings_are_read_through_the_gateway_queue(app_with):
    http, kite, client = app_with({"/portfolio/holdings": (200, {"status": "success", "data": HOLDINGS})})
    body = http.get("/api/account/holdings").json()
    assert body["provider"] == "KITE" and body["read"] == "holdings" and body["data"] == HOLDINGS
    assert kite.paths == ["/portfolio/holdings"] and sum(client.queue_granted.values()) == 1


def test_every_named_account_read_maps_to_its_kite_path_and_an_unknown_name_is_404(app_with):
    http, kite, _ = app_with({})
    for name, path in gateway_reads.ACCOUNT_PATHS.items():
        assert http.get(f"/api/account/{name}").status_code == 200
    assert kite.paths == list(gateway_reads.ACCOUNT_PATHS.values())
    assert http.get("/api/account/place_order").status_code == 404
    assert len(kite.paths) == len(gateway_reads.ACCOUNT_PATHS)


def test_a_rejected_token_is_a_503_with_its_status(app_with):
    http, _, _ = app_with({"/portfolio/holdings": (403, {"status": "error", "error_type": "TokenException",
                                                         "message": "SIMULATED"})})
    r = http.get("/api/account/holdings")
    assert r.status_code == 503 and r.json()["status"] == "TOKEN_EXPIRED"


def test_the_permission_probe_reports_each_endpoint_as_kite_answered(app_with):
    http, kite, _ = app_with({"/quote": (403, {"status": "error", "error_type": "PermissionException",
                                                "message": "Insufficient permission for that call."})})
    checks = http.get("/api/diagnostics/kite").json()["checks"]
    assert [c["name"] for c in checks] == ["profile", "margins", "quoteLtp", "quote", "historical"]
    quote = next(c for c in checks if c["name"] == "quote")
    assert quote == {"name": "quote", "ok": False, "httpStatus": 403, "errorType": "PermissionException",
                     "message": "Insufficient permission for that call."}
    assert all(c["ok"] for c in checks if c["name"] != "quote") and len(kite.paths) == 5


def test_health_carries_the_shared_limiter_usage(app_with):
    http, _, _ = app_with({})
    assert http.get("/health").json()["kite_limiter_usage"] == {"status": "OK", "families": {"quote": {"used": 3}}}


def test_the_switch_is_off_unless_set():
    assert gateway_reads.on({}) is False and gateway_reads.on({gateway_reads.SWITCH: "0"}) is False
    assert gateway_reads.on({gateway_reads.SWITCH: "1"}) and gateway_reads.on({gateway_reads.SWITCH: "on"})

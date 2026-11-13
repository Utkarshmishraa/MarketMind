"""T-1554: with MIA_KITE_GATEWAY_READS on, the Server reads holdings and runs the Kite permission probe through the
market-data gateway instead of calling Kite itself; off (the default) it reads as before. SIMULATED answers only."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from shared.contracts import gateway_reads
from src.controllers import broker_controller
from src.services import holdings_sync_service as svc
from src.services import insight_data_client as gw


def _no_direct_kite(monkeypatch):
    from src.services import broker_positions as bp
    monkeypatch.setattr(bp, "_headers", lambda: (_ for _ in ()).throw(AssertionError("direct Kite read")))
    monkeypatch.setattr(broker_controller.httpx, "get", lambda *a, **k: (_ for _ in ()).throw(AssertionError("direct Kite read")))


@pytest.fixture
def facade(monkeypatch):
    auth = SimpleNamespace(_read_env=lambda name: "SIMULATED", api_key_hint=lambda key: "SIM…")
    monkeypatch.setattr(broker_controller, "_facade", lambda: SimpleNamespace(kite_auth_service=auth))


def test_holdings_come_from_the_gateway_when_switched_on(monkeypatch):
    monkeypatch.setenv(gateway_reads.SWITCH, "1")
    _no_direct_kite(monkeypatch)
    rows = [{"tradingsymbol": "SIMINFY", "quantity": 10}]
    monkeypatch.setattr(gw, "account", lambda name: rows if name == "holdings" else None)
    assert svc._try_kite_api_direct() == (rows, "kite_api")


def test_a_rejected_session_at_the_gateway_reads_as_rejected(monkeypatch):
    monkeypatch.setenv(gateway_reads.SWITCH, "1")
    _no_direct_kite(monkeypatch)

    def rejected(name):
        raise gw.GatewayReadError("SIMULATED expired", "TOKEN_EXPIRED")
    monkeypatch.setattr(gw, "account", rejected)
    assert svc._try_kite_api_direct() == (None, "rejected")


def test_the_probe_runs_at_the_gateway_when_switched_on(monkeypatch, facade):
    monkeypatch.setenv(gateway_reads.SWITCH, "1")
    _no_direct_kite(monkeypatch)
    checks = [{"name": "quote", "ok": False, "httpStatus": 403, "errorType": "PermissionException",
               "message": "Insufficient permission for that call."}]
    monkeypatch.setattr(gw, "kite_diagnostics", lambda: checks)
    out = broker_controller.kite_diagnostics()
    assert out["checks"] == checks and out["scopePermissionIssueDetected"] and out["connected"]


def test_switched_off_the_probe_still_asks_kite_for_each_endpoint(monkeypatch, facade):
    monkeypatch.delenv(gateway_reads.SWITCH, raising=False)
    monkeypatch.setattr(gw, "kite_diagnostics", lambda: (_ for _ in ()).throw(AssertionError("gateway read")))
    asked = []

    class Reply:
        status_code, text = 200, "{}"

        @staticmethod
        def json():
            return {"status": "success"}

    def get(url, params=None, headers=None, timeout=None):
        asked.append(url.split("api.kite.trade", 1)[1].split("?", 1)[0])
        return Reply()
    monkeypatch.setattr(broker_controller.httpx, "get", get)
    from src.services import broker_positions as bp
    slots = []
    monkeypatch.setattr(bp, "_kite_wait", lambda family, account=None: slots.append((family, account)))
    out = broker_controller.kite_diagnostics()
    assert asked == ["/user/profile", "/user/margins", "/quote/ltp", "/quote", "/instruments/historical/779521/day"]
    assert all(c["ok"] for c in out["checks"]) and out["message"] == "Diagnostics completed."
    # T-3408: each probe takes the primary key's shared slot first (old code: none, two quote calls back to back)
    assert slots == [("other", None), ("other", None), ("quote", None), ("quote", None), ("historical", None)]

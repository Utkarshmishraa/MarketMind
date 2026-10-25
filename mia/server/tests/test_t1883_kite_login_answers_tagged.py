"""T-1883: the server's Kite-login answers (margins SESSION_INVALID, positions with no valid session, holdings re-auth)
are an expected state: 503 with the X-MarketMind-Unavailable tag and Retry-After, so the Operations 5xx figures count
them as unavailable, not as server faults (live 25 Oct, Kite logged out: SERVER 47 of 444 answers counted as 5xx, all
/broker/kite/margins and /broker/kite/positions). A real failure stays an untagged 5xx. Mocked Kite, no network."""
import sys
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

MIA_ROOT = Path(__file__).resolve().parents[2]
if str(MIA_ROOT) not in sys.path:
    sys.path.append(str(MIA_ROOT))

from market_observability.client import unavailable_tag  # noqa: E402
from market_observability.ops_minutes import counts_as_server_error  # noqa: E402
from src.controllers import broker_controller  # noqa: E402
from src.services import broker_positions as bp  # noqa: E402
from src.services import margins_service as ms  # noqa: E402


@pytest.fixture(autouse=True)
def isolated(monkeypatch):
    monkeypatch.setattr(bp.kite_auth_service, "_read_env", lambda key: "fake")
    monkeypatch.setattr(bp, "_kite_wait", lambda family: None)
    ms.clear_cache()
    yield
    ms.clear_cache()


def client():
    app = FastAPI()
    app.include_router(broker_controller.router)
    return TestClient(app)


def kite(status):
    return httpx.Client(transport=httpx.MockTransport(lambda request: httpx.Response(
        status, json={"status": "error", "message": "Incorrect api_key or access_token", "error_type": "TokenException"})))


def counted_as_fault(response) -> bool:
    return counts_as_server_error(response.status_code, unavailable_tag(response.headers.get("x-marketmind-unavailable")))


def test_margins_kite_login_answer_is_tagged_unavailable(monkeypatch):
    monkeypatch.setattr(ms, "_new_client", lambda: kite(403))
    response = client().get("/broker/kite/margins")
    assert response.status_code == 503 and response.json() == {"detail": "SESSION_INVALID"}
    assert response.headers["x-marketmind-unavailable"] == "kite-login" and response.headers["retry-after"] == "60"
    assert response.headers["cache-control"] == "no-store"
    assert not counted_as_fault(response)


def test_margins_real_failure_stays_a_server_error(monkeypatch):
    monkeypatch.setattr(ms, "_new_client", lambda: kite(500))
    response = client().get("/broker/kite/margins")
    assert response.status_code == 503 and response.json() == {"detail": ms.UNAVAILABLE}
    assert "x-marketmind-unavailable" not in response.headers
    assert counted_as_fault(response)


@pytest.mark.parametrize("error, tagged", [(bp.KiteSessionInvalid(bp.SESSION_INVALID), True),
                                           (bp.KiteUnconfigured("no key"), True),
                                           (bp.KiteUnavailable("timeout"), False)])
def test_positions_kite_login_answers_are_tagged_other_failures_are_not(monkeypatch, error, tagged):
    def fail():
        raise error
    monkeypatch.setattr(bp, "positions", fail)
    response = client().get("/broker/kite/positions")
    assert response.status_code == 503
    assert (response.headers.get("x-marketmind-unavailable") == "kite-login") is tagged
    assert counted_as_fault(response) is not tagged

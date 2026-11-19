"""T-4132: the ideas app answers through the one HTTP chain (shared.observability.http_chain): request ids on every answer
(a refused write too: the chain is outside the service-token guard), one console line per answer with the ideas budget of
core/config/ui/perf-budget.json, the owner's capital and risk reads kept out of it, the frame-ancestors / SAMEORIGIN headers
the Desk's frame needs (the chain adds its DENY defaults only where a header is absent), and the one error shape with
``detail`` kept for the callers. Fails on the old app (no chain: no request id on a 401, no answer line, a bare 404)."""
from __future__ import annotations

import logging

from fastapi.testclient import TestClient

from ideas import api
from ideas.tests.test_runtime import make_settings
from shared.observability import route_timing
from shared.observability.http_chain import HIDDEN, PRIVATE_BODY_PATHS
from shared.observability.service_token import HEADER, REFUSAL, read_token


def make_client(tmp_path) -> TestClient:
    route_timing.reset()
    return TestClient(api.create_app(make_settings(tmp_path / "o.sqlite3")), raise_server_exceptions=False)


def lines(caplog) -> list[str]:
    return [r.log_fields["line"] for r in caplog.records if getattr(r, "log_event", None) == "http_answer"]


def test_the_ideas_app_installs_the_chain_with_its_budget_owner(tmp_path):
    app = make_client(tmp_path).app
    assert app.state.http_chain == "ideas" and app.state.service_token_guard is True


def test_a_read_carries_the_request_ids_and_keeps_the_frame_headers_of_the_desk(tmp_path):
    response = make_client(tmp_path).get("/health/live")
    assert response.headers["x-request-id"] and response.headers["x-correlation-id"]
    assert response.headers["x-frame-options"] == "SAMEORIGIN"             # not the chain's DENY default
    assert "frame-ancestors 'self'" in response.headers["content-security-policy"]
    assert response.headers["x-content-type-options"] == "nosniff"          # the chain's default where the app set none


def test_a_refused_write_has_its_request_id_and_is_still_refused_as_before(tmp_path):
    client = make_client(tmp_path)
    client.headers.pop(HEADER, None)
    response = client.post("/api/ideas/status-probe-that-needs-the-token", json={})
    assert response.status_code == 401 and response.json() == REFUSAL
    assert response.headers["x-request-id"]                                 # the guard used to answer before any id existed
    assert read_token()


def test_each_answer_says_its_route_status_time_and_budget(tmp_path, caplog):
    caplog.set_level(logging.INFO, logger="http")
    make_client(tmp_path).get("/api/ideas/no-such-route")
    [line] = [x for x in lines(caplog) if x.startswith("GET /api/ideas/no-such-route answered 404")]
    assert " ms (budget " in line and " #" in line


def test_the_capital_and_risk_reads_never_show_their_body_on_the_console(tmp_path, caplog):
    for path in ("/api/ideas/risk-day", "/api/ideas/risk-budget", "/api/ideas/personal/positions",
                 "/api/ideas/day-review", "/api/ideas/pretrade/x"):
        assert PRIVATE_BODY_PATHS.search(path), path
    caplog.set_level(logging.INFO, logger="http")
    make_client(tmp_path).get("/api/ideas/risk-day")
    [line] = [x for x in lines(caplog) if x.startswith("GET /api/ideas/risk-day answered")]
    assert HIDDEN in line


def test_an_unknown_route_answers_the_one_error_shape_with_detail_kept(tmp_path):
    response = make_client(tmp_path).get("/api/ideas/no-such-route")
    assert response.status_code == 404 and response.json()["detail"] == "Not Found"
    assert {"action", "outcome", "reason", "hint"} <= set(response.json())
    assert response.headers["x-request-id"]

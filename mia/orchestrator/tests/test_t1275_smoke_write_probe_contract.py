"""T-1275: the post-deploy smoke's write probe (scripts/smoke-write-probe.cjs) relies on decisions answering its
POST /api/orchestrator/alerts/ack with a JSON array body as 401 without the service token and 422 (detail = a list)
with it, before any acknowledgement code runs. This pins that contract with the real router and the real token guard,
so a change that would let the probe write (or answer like the proxy's own 404) fails here, not on the live PC."""
from fastapi import FastAPI
from fastapi.testclient import TestClient

from market_observability.service_token import ENV, HEADER, install_service_token_guard
from orchestrator.alert_acks_router import build_router

PROBE_PATH = "/api/orchestrator/alerts/ack"   # = scripts/smoke-write-probe.cjs PROBE_PATH after /mia-backend/orchestrator


class NoWrites:
    def __getattr__(self, name):
        raise AssertionError(f"the probe reached alert_acks.{name}: it must be refused before any write")


def _client(tmp_path, monkeypatch):
    token = tmp_path / "service-token"
    token.write_text("t1275-token", encoding="utf-8")
    monkeypatch.setenv(ENV, str(token))
    app = FastAPI()
    install_service_token_guard(app, "decisions")
    app.include_router(build_router(NoWrites()))
    return TestClient(app)


def test_with_the_token_the_array_body_is_a_422_list_and_nothing_runs(tmp_path, monkeypatch):
    r = _client(tmp_path, monkeypatch).post(PROBE_PATH, content="[]", headers={HEADER: "t1275-token", "Content-Type": "application/json"})
    assert r.status_code == 422 and isinstance(r.json()["detail"], list)


def test_without_the_token_it_is_401_not_404(tmp_path, monkeypatch):
    r = _client(tmp_path, monkeypatch).post(PROBE_PATH, content="[]", headers={"Content-Type": "application/json"})
    assert r.status_code == 401 and r.json() == {"detail": "service token required"}


def test_the_probe_path_in_the_smoke_matches_this_route():
    from pathlib import Path
    probe = (Path(__file__).resolve().parents[3] / "scripts" / "smoke-write-probe.cjs").read_text(encoding="utf-8")
    assert f"'/mia-backend/orchestrator{PROBE_PATH}'" in probe and "PROBE_BODY = '[]'" in probe

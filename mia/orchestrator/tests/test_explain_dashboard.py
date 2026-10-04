"""T-178: evidence for AIAD's grounded dashboard/idea explanations (SIMULATED data)."""
import json

from orchestrator import explain


def test_clean_drops_credentials_and_renames_harmless_session_keys():
    out = explain.clean({"api_key": "x", "access_token": "y", "kite_secret": "z", "instrument_token": "256265",
                         "session_state": "OPEN", "opened_session": "2026-10-05", "nested": {"authorization": "b", "ok": 1}})
    assert "api_key" not in out and "access_token" not in out and "kite_secret" not in out
    assert out["instrument_token"] == "256265" and out["opened_session"] == "2026-10-05"
    assert out["sess_state"] == "OPEN" and out["nested"] == {"ok": 1}


def test_fit_keeps_the_important_sections_within_budget():
    big = {"operations": "x" * 5000, "signals": "y" * 5000, "market": ["z" * 200] * 40,
           "latest_decision": {"decision": "NO_TRADE", "blocks": ["PROVIDER_DISAGREEMENT"]}, "release": {"status": "BLOCKED"}}
    ev = explain.dashboard_evidence(big)
    assert len(json.dumps(ev)) <= explain.MAX_CHARS
    assert ev["latest_decision"]["decision"] == "NO_TRADE" and ev["release"]["status"] == "BLOCKED"


def _app(tmp_path, monkeypatch=None):
    import dataclasses

    import httpx
    if monkeypatch is not None:   # the endpoint's self-calls answer 503 at once instead of touching the network
        real = httpx.AsyncClient
        monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: real(
            transport=httpx.MockTransport(lambda request: httpx.Response(503)), **{k: v for k, v in kw.items() if k != "transport"}))

    from orchestrator.api import create_app
    from orchestrator.tests.test_runtime import make_settings
    # port 9: the endpoint's self-calls fail fast instead of reaching a live Orchestrator on this machine
    return create_app(dataclasses.replace(make_settings(tmp_path / "o.db"), port=9, trade_tracker_url=None))


def test_dashboard_endpoint_asks_aiad_with_the_dashboard_evidence(monkeypatch, tmp_path):
    from fastapi.testclient import TestClient

    from orchestrator import aiad_text
    seen = {}

    async def fake_answer(question, evidence, purpose="dashboard"):
        seen.update(question=question, evidence=evidence)
        return {"answer": "SIMULATED explanation", "model": "qwen3:14b", "checks": [{"name": "grounded_in_evidence", "passed": True}],
                "warnings": [], "seconds": 3.0, "disclaimer": "advisory"}

    monkeypatch.setattr(aiad_text, "answer", fake_answer)
    app = _app(tmp_path, monkeypatch)
    body = TestClient(app).get("/api/orchestrator/explain/dashboard?question=Why%20is%20alert%20release%20blocked%3F").json()
    assert body["answer"] == "SIMULATED explanation" and body["provider"] == "AIAD"
    assert seen["question"].startswith("Why is alert release blocked") and "note" in seen["evidence"]


def test_dashboard_endpoint_reports_aiad_unavailable(monkeypatch, tmp_path):
    from fastapi.testclient import TestClient

    from orchestrator import aiad_text

    async def down(*_a, **_k):
        raise aiad_text.AiadUnavailable("AIAD unreachable: ConnectError")

    monkeypatch.setattr(aiad_text, "answer", down)
    app = _app(tmp_path, monkeypatch)
    r = TestClient(app).get("/api/orchestrator/explain/dashboard")
    assert r.status_code == 503 and "AIAD" in r.json()["detail"]

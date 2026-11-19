import threading
import time

import pytest
from fastapi.testclient import TestClient

from aiad.api import app as api_app
from aiad.api.app import create_app
from aiad.api.jobs import JobManager
from aiad.intelligence.contracts import IntelligenceResult
from aiad.security.clients import create_client, list_clients, revoke, verify
from aiad.storage.db import connect, migrate
from tests.test_intelligence_market import FIXTURE

BODY = {"domain": "market", "task": "explain_decision", "context": FIXTURE}


@pytest.fixture
def conn(tmp_path):
    c = connect(tmp_path / "t.sqlite3")
    migrate(c)
    return c


# ---- tokens ----

def test_tokens_are_shown_once_stored_only_as_a_hash_and_scoped(conn):
    token = create_client(conn, "mia")
    assert token.startswith("aiad_") and len(token) > 40
    stored = conn.execute("SELECT name, token_hash, scopes FROM api_clients").fetchone()
    assert token not in " ".join(map(str, stored)) and len(stored[1]) == 64  # a SHA-256 hex digest
    assert verify(conn, token, "intelligence") == "mia"
    assert verify(conn, token, "admin") is None  # not granted
    assert verify(conn, token + "x", "intelligence") is None


@pytest.mark.parametrize("bad", [None, "", "Bearer x", "aiad_", "aiad_" + "a" * 300, "plain"])
def test_malformed_or_unknown_tokens_never_verify(conn, bad):
    create_client(conn, "mia")
    assert verify(conn, bad, "intelligence") is None


def test_revocation_is_immediate_and_names_are_validated(conn):
    token = create_client(conn, "mia")
    assert revoke(conn, "mia") is True and revoke(conn, "mia") is False
    assert verify(conn, token, "intelligence") is None
    for bad in ("", "Has Space", "UPPER", "x" * 41, "../etc"):
        with pytest.raises(ValueError):
            create_client(conn, bad)
    with pytest.raises(ValueError):
        create_client(conn, "ok", scopes=("root",))
    create_client(conn, "dup")
    with pytest.raises(ValueError):
        create_client(conn, "dup")
    names = {r["name"]: r for r in list_clients(conn)}
    assert names["mia"]["revoked_at"] is not None and "token" not in str(list_clients(conn)).lower().replace("token_hash", "")


# ---- job manager ----

def wait_for(job_getter, states=("done", "error", "cancelled", "expired"), timeout=5.0):
    end = time.time() + timeout
    while time.time() < end:
        job = job_getter()
        if job is not None and job.status in states:
            return job
        time.sleep(0.01)
    raise AssertionError("job did not finish")


def test_a_job_runs_and_other_clients_cannot_see_it():
    mgr = JobManager(threading.Lock())
    jid = mgr.submit("mia", lambda cancel: {"answer": 42})
    assert wait_for(lambda: mgr.get(jid, "mia")).result == {"answer": 42}
    assert mgr.get(jid, "other") is None and mgr.cancel(jid, "other") is False


def test_jobs_queue_behind_a_busy_model_then_run():
    lock = threading.Lock()
    lock.acquire()  # a chat or another job is using the model
    mgr = JobManager(lock)
    jid = mgr.submit("mia", lambda cancel: {"ok": True})
    time.sleep(0.4)
    assert mgr.get(jid, "mia").status == "queued"
    lock.release()
    assert wait_for(lambda: mgr.get(jid, "mia")).status == "done"


def test_a_queued_job_can_be_cancelled_and_never_runs():
    lock = threading.Lock()
    lock.acquire()
    ran = []
    mgr = JobManager(lock)
    jid = mgr.submit("mia", lambda cancel: ran.append(1) or {})
    assert mgr.cancel(jid, "mia") is True
    assert wait_for(lambda: mgr.get(jid, "mia")).status == "cancelled"
    lock.release()
    time.sleep(0.3)
    assert ran == []


def test_a_job_that_waits_past_its_deadline_expires():
    lock = threading.Lock()
    lock.acquire()
    mgr = JobManager(lock)
    jid = mgr.submit("mia", lambda cancel: {}, deadline_seconds=1.0)
    job = wait_for(lambda: mgr.get(jid, "mia"), timeout=6.0)
    assert job.status == "expired" and "waited too long" in job.error
    lock.release()


def test_unexpected_errors_do_not_leak_exception_text():
    mgr = JobManager(threading.Lock())

    def boom(cancel):
        raise RuntimeError("C:/secret/path token=abc123abc123abc123")

    jid = mgr.submit("mia", boom)
    job = wait_for(lambda: mgr.get(jid, "mia"))
    assert job.status == "error" and job.error == "the analysis failed unexpectedly" and job.result is None


def test_finished_jobs_are_pruned_after_retention_and_the_lock_is_always_released(monkeypatch):
    clock = {"t": 0.0}
    lock = threading.Lock()
    mgr = JobManager(lock, clock=lambda: clock["t"])
    jid = mgr.submit("mia", lambda cancel: {"x": 1})
    wait_for(lambda: mgr.get(jid, "mia"))
    assert not lock.locked()
    clock["t"] = 10_000.0
    mgr.submit("mia", lambda cancel: {})  # submitting prunes
    assert mgr.get(jid, "mia") is None


# ---- HTTP surface ----

def fake_result(req, conn, **kw):
    return IntelligenceResult(request_id=req.request_id, domain=req.domain, task=req.task, status="ok",
                              result={"summary": "fine"})


@pytest.fixture
def svc(tmp_path, monkeypatch):
    db = tmp_path / "svc.sqlite3"
    c = connect(db)
    migrate(c)
    token = create_client(c, "mia")
    other = create_client(c, "other")
    c.close()
    monkeypatch.setattr(api_app, "run_intelligence", fake_result)
    client = TestClient(create_app("ui-session-token", db_path=db), base_url="http://127.0.0.1:8766")
    return client, token, other


def auth(token):
    return {"Authorization": f"Bearer {token}"}


def poll(client, token, jid):
    for _ in range(300):
        r = client.get(f"/v1/intelligence/jobs/{jid}", headers=auth(token))
        if r.json()["status"] in ("done", "error", "cancelled", "expired"):
            return r.json()
        time.sleep(0.02)
    raise AssertionError("no result")


def test_submit_poll_and_read_a_result(svc):
    client, token, _ = svc
    r = client.post("/v1/intelligence/jobs", json=BODY, headers=auth(token))
    assert r.status_code == 202 and r.json()["status"] == "queued"
    done = poll(client, token, r.json()["job_id"])
    assert done["status"] == "done" and done["result"]["advisory"] is True and done["result"]["status"] == "ok"


def test_synchronous_analyze_returns_the_result_directly(svc):
    client, token, _ = svc
    r = client.post("/v1/intelligence/analyze?wait=10", json=BODY, headers=auth(token))
    assert r.status_code == 200 and r.json()["status"] == "done"


def test_analyze_returns_202_with_a_job_id_when_the_model_is_busy(svc, monkeypatch):
    client, token, _ = svc
    gate = threading.Event()

    def slow(req, conn, **kw):
        gate.wait(timeout=10)
        return fake_result(req, conn)

    monkeypatch.setattr(api_app, "run_intelligence", slow)
    r = client.post("/v1/intelligence/analyze?wait=0.3", json=BODY, headers=auth(token))
    assert r.status_code == 202 and "job_id" in r.json()
    gate.set()
    assert poll(client, token, r.json()["job_id"])["status"] == "done"


def test_clients_cannot_read_or_cancel_each_others_jobs(svc):
    client, token, other = svc
    jid = client.post("/v1/intelligence/jobs", json=BODY, headers=auth(token)).json()["job_id"]
    assert client.get(f"/v1/intelligence/jobs/{jid}", headers=auth(other)).status_code == 404
    assert client.delete(f"/v1/intelligence/jobs/{jid}", headers=auth(other)).json() == {"cancelled": False}


@pytest.mark.parametrize("headers", [
    {}, {"Authorization": "Bearer nope"}, {"Authorization": "Basic abc"}, {"Authorization": "ui-session-token"},
    {"X-AIAD-Token": "ui-session-token"},  # the browser session token is not a client token
])
def test_missing_wrong_or_browser_credentials_are_refused(svc, headers):
    client, _, _ = svc
    assert client.post("/v1/intelligence/jobs", json=BODY, headers=headers).status_code == 401


def test_revoked_tokens_stop_working_at_once(svc, tmp_path):
    client, token, _ = svc
    assert client.post("/v1/intelligence/jobs", json=BODY, headers=auth(token)).status_code == 202
    c = connect(tmp_path / "svc.sqlite3")
    revoke(c, "mia")
    c.close()
    assert client.post("/v1/intelligence/jobs", json=BODY, headers=auth(token)).status_code == 401


def test_service_endpoints_refuse_browsers_and_foreign_hosts(svc):
    client, token, _ = svc
    assert client.post("/v1/intelligence/jobs", json=BODY,
                       headers={**auth(token), "Origin": "http://evil.example"}).status_code == 403
    assert client.post("/v1/intelligence/jobs", json=BODY, headers={**auth(token), "Host": "evil.example"}).status_code == 403


def test_a_client_token_cannot_reach_ui_endpoints(svc):
    client, token, _ = svc
    for method, path in (("get", "/v1/health"), ("get", "/v1/evidence"), ("get", "/v1/hardware")):
        r = getattr(client, method)(path, headers=auth(token))
        assert r.status_code == 401, path


def test_the_request_body_is_validated(svc):
    client, token, _ = svc
    assert client.post("/v1/intelligence/jobs", json={**BODY, "place_order": True}, headers=auth(token)).status_code == 422
    assert client.post("/v1/intelligence/jobs", json={"domain": "market"}, headers=auth(token)).status_code == 422
    big = {**BODY, "context": {"blob": "x" * 300_000}}
    assert client.post("/v1/intelligence/jobs", json=big, headers=auth(token)).status_code == 413


def test_rate_limiting_is_per_client(svc, monkeypatch):
    client, token, other = svc
    monkeypatch.setattr(api_app, "CLIENT_REQUESTS_PER_MINUTE", 3)
    codes = [client.get("/v1/intelligence/jobs/none", headers=auth(token)).status_code for _ in range(5)]
    assert codes == [404, 404, 404, 429, 429]
    assert client.get("/v1/intelligence/jobs/none", headers=auth(other)).status_code == 404  # others unaffected


def test_high_priority_jobs_jump_the_queue_and_equal_priorities_keep_arrival_order():
    lock = threading.Lock()
    mgr = JobManager(lock)
    order = []

    def runner(name):
        def run(_cancel):
            order.append(name)
            return {"ok": name}
        return run
    lock.acquire()  # the model is busy (e.g. chat) while jobs arrive
    ids = [mgr.submit("mia", runner("news-1"), priority="low"), mgr.submit("mia", runner("summary"), priority="normal"),
           mgr.submit("mia", runner("signal-a"), priority="high"), mgr.submit("mia", runner("signal-b"), priority="high")]
    time.sleep(0.3)
    lock.release()
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline and not all(mgr.get(i, "mia").is_finished for i in ids):
        time.sleep(0.05)
    assert order == ["signal-a", "signal-b", "summary", "news-1"]


def test_every_request_is_logged_with_evidence_model_and_timing(svc):
    client, token, _ = svc
    jid = client.post("/v1/intelligence/jobs", json={**BODY, "constraints": {"priority": "high"}}, headers=auth(token)).json()["job_id"]
    assert poll(client, token, jid)["status"] == "done"
    ui = {"x-aiad-token": "ui-session-token"}
    items = client.get("/v1/data/requests", headers=ui).json()["items"]
    assert items[0]["client"] == "mia" and items[0]["capability"] == "market/explain_decision"
    assert items[0]["priority"] == "high" and items[0]["status"] == "ok" and items[0]["context"] is None
    assert client.get("/v1/data/requests").status_code == 401  # UI session token required


def test_rate_limit_budget_is_per_calling_service_not_per_token_t4217(svc, monkeypatch):
    """T-4217: broker, ideas, trades and jobs all send the one `mia` token; one service's burst must not use up the others'."""
    first, token, _ = svc
    monkeypatch.setattr(api_app, "CLIENT_REQUESTS_PER_MINUTE", 3)
    broker = TestClient(first.app, base_url="http://127.0.0.1:8766", client=("172.20.0.5", 5000))
    ideas = TestClient(first.app, base_url="http://127.0.0.1:8766", client=("172.20.0.6", 5000))
    codes = [broker.get("/v1/intelligence/jobs/none", headers=auth(token)).status_code for _ in range(5)]
    assert codes == [404, 404, 404, 429, 429]
    refused = broker.get("/v1/intelligence/jobs/none", headers=auth(token))
    assert refused.status_code == 429 and int(refused.headers["Retry-After"]) >= 1
    assert ideas.get("/v1/intelligence/jobs/none", headers=auth(token)).status_code == 404   # a different service

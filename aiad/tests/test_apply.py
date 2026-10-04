import json
import os
import time

import pytest
from fastapi.testclient import TestClient

from aiad.api import propose_stream
from aiad.api.app import create_app
from aiad.api.proposals import ProposalStore
from aiad.context.repository import RepositoryIndex
from aiad.core import apply as apply_mod
from aiad.core.agent import ProposeResult
from aiad.core.apply import apply_proposal
from aiad.core.local_run import RunReport
from aiad.core.patching import sha256
from aiad.core.router import RouteDecision
from aiad.storage.db import connect, migrate

OLD = "def f():\n    return 1\n"
NEW = "def f():\n    return 2\n"
H = {"X-AIAD-Token": "tok"}


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    (root / "a.py").write_bytes(OLD.encode())
    (root / "b.py").write_bytes(b"x = 1\n")
    (root / ".env").write_bytes(b"API_KEY=sk-live-abcdefghijklmnop1234\n")
    return root


def test_applies_and_writes_exact_bytes(repo):
    r = apply_proposal(repo, {"a.py": NEW}, {"a.py": sha256(OLD)})
    assert r.ok and r.applied == ["a.py"]
    assert (repo / "a.py").read_bytes() == NEW.encode()
    assert not list(repo.glob(".aiad-*.tmp"))  # no temp files left behind


def test_duplicate_canonical_target_is_rejected_before_any_write(repo):
    result = apply_proposal(
        repo, {"a.py": NEW, "./a.py": "wrong"},
        {"a.py": sha256(OLD), "./a.py": sha256(OLD)},
    )
    assert not result.ok and "DUPLICATE_TARGET" in result.errors[0]
    assert (repo / "a.py").read_bytes() == OLD.encode()


def test_index_refresh_failure_reports_successful_apply(api, monkeypatch):
    client, project_id, root = api
    proposal_id, _ = propose_id(client, project_id)

    def fail_refresh(*_args, **_kwargs):
        raise OSError("synthetic index failure")

    monkeypatch.setattr(RepositoryIndex, "index", fail_refresh)
    response = client.post(
        "/v1/apply", json={"proposal_id": proposal_id, "confirm": True}, headers=H
    )
    assert response.status_code == 200
    assert response.json()["ok"] and response.json()["applied"] == ["a.py"]
    assert "index refresh failed" in response.json()["warnings"][0]
    assert (root / "a.py").read_bytes() == NEW.encode()
    assert client.post(
        "/v1/apply", json={"proposal_id": proposal_id, "confirm": True}, headers=H
    ).status_code == 404


def test_crlf_files_keep_crlf(repo):
    old, new = OLD.replace("\n", "\r\n"), NEW.replace("\n", "\r\n")
    (repo / "a.py").write_bytes(old.encode())
    assert apply_proposal(repo, {"a.py": new}, {"a.py": sha256(old)}).ok
    assert (repo / "a.py").read_bytes() == new.encode()


def test_refuses_when_file_changed_since_proposal_and_writes_nothing(repo):
    (repo / "a.py").write_bytes(b"def f():\n    return 99  # edited by the user\n")
    r = apply_proposal(repo, {"a.py": NEW, "b.py": "x = 2\n"},
                       {"a.py": sha256(OLD), "b.py": sha256("x = 1\n")})
    assert not r.ok and "changed since the proposal" in r.errors[0]
    assert (repo / "b.py").read_bytes() == b"x = 1\n"  # all-or-nothing: the good file was not touched
    assert b"edited by the user" in (repo / "a.py").read_bytes()


@pytest.mark.parametrize("rel", [".env", "../outside.py", "sub/../../x.py", "nope.py", "C:/Windows/win.ini", ".git/config"])
def test_refuses_sensitive_traversal_missing_and_absolute_paths(repo, rel):
    r = apply_proposal(repo, {rel: "x"}, {rel: sha256("x")})
    assert not r.ok and r.applied == []
    assert b"sk-live" in (repo / ".env").read_bytes()


def test_refuses_empty_or_mismatched_proposals(repo):
    assert not apply_proposal(repo, {}, {}).ok
    assert not apply_proposal(repo, {"a.py": NEW}, {}).ok
    assert not apply_proposal(repo, {"a.py": NEW}, {"b.py": "x"}).ok


def test_refuses_non_utf8_and_hardlinked_files(repo, tmp_path):
    (repo / "bin.py").write_bytes(b"\xff\xfe\x00bad")
    assert "UTF-8" in apply_proposal(repo, {"bin.py": "x"}, {"bin.py": sha256("x")}).errors[0]
    outside = tmp_path / "outside.py"
    outside.write_bytes(b"x = 1\n")
    try:
        os.link(outside, repo / "linked.py")
    except OSError:
        pytest.skip("hard links unavailable")
    r = apply_proposal(repo, {"linked.py": "x = 2\n"}, {"linked.py": sha256("x = 1\n")})
    assert not r.ok and outside.read_bytes() == b"x = 1\n"


def test_failed_write_rolls_back_files_already_replaced(repo, monkeypatch):
    real = apply_mod._atomic_write
    calls = {"n": 0}

    def flaky(path, text):
        calls["n"] += 1
        if calls["n"] == 2:
            raise OSError("disk full")
        return real(path, text)

    monkeypatch.setattr(apply_mod, "_atomic_write", flaky)
    r = apply_proposal(repo, {"a.py": NEW, "b.py": "x = 2\n"},
                       {"a.py": sha256(OLD), "b.py": sha256("x = 1\n")})
    assert not r.ok and "rolled back" in r.errors[-1]
    assert (repo / "a.py").read_bytes() == OLD.encode() and (repo / "b.py").read_bytes() == b"x = 1\n"


# ---- store ----

def test_store_is_single_use_expires_and_is_capped():
    s = ProposalStore(ttl_seconds=0.05, max_items=2)
    key = s.put("p", {"a.py": "x"}, {"a.py": "h"})
    assert s.take(key).project_id == "p" and s.take(key) is None  # replay finds nothing
    k2 = s.put("p", {}, {})
    time.sleep(0.08)
    assert s.take(k2) is None  # expired
    s2 = ProposalStore(max_items=2)
    keys = [s2.put("p", {}, {}) for _ in range(3)]
    assert len(s2) == 2 and s2.take(keys[0]) is None  # oldest dropped
    assert s2.take("not-a-key") is None


# ---- API ----

@pytest.fixture
def api(tmp_path, repo, monkeypatch):
    db = tmp_path / "api.sqlite3"
    migrate(connect(db))
    idx = RepositoryIndex(tmp_path / "repo-index")
    pid = idx.attach(repo).project_id
    idx.index(pid)
    idx.close()

    def fake_propose(task, index, project_id, conn, **kw):
        return ProposeResult(
            passed=True, route=RouteDecision(action="run_local", provider="ollama", model_id="m", reason="ok"),
            diff="d", files=["a.py"], source_hashes={"a.py": sha256(OLD)}, new_sources={"a.py": NEW},
            attempts=[RunReport(outcome="pass")])

    monkeypatch.setattr(propose_stream, "propose_patch", fake_propose)
    return TestClient(create_app("tok", db_path=db), base_url="http://127.0.0.1:8766"), pid, repo


def propose_id(client, pid):
    with client.stream("POST", "/v1/propose", json={"project_id": pid, "task": "set it to two"}, headers=H) as r:
        events = [json.loads(line[6:]) for line in r.iter_lines() if line.startswith("data: ")]
    result = events[-1]
    assert result["type"] == "result" and result["passed"]
    return result["proposal_id"], result


def test_propose_then_apply_end_to_end_and_index_refreshes(api):
    client, pid, repo = api
    pid_, result = propose_id(client, pid)
    assert "new_sources" not in json.dumps(result)  # file content never goes to the browser twice
    assert (repo / "a.py").read_bytes() == OLD.encode()  # nothing written by proposing
    r = client.post("/v1/apply", json={"proposal_id": pid_, "confirm": True}, headers=H)
    assert r.status_code == 200 and r.json() == {"ok": True, "applied": ["a.py"], "errors": []}
    assert (repo / "a.py").read_bytes() == NEW.encode()
    replay = client.post("/v1/apply", json={"proposal_id": pid_, "confirm": True}, headers=H)
    assert replay.status_code == 404  # single use


def test_apply_requires_confirmation_auth_and_a_known_id(api):
    client, pid, repo = api
    pid_, _ = propose_id(client, pid)
    body = {"proposal_id": pid_, "confirm": True}
    assert client.post("/v1/apply", json=body).status_code == 401
    assert client.post("/v1/apply", json=body, headers={**H, "Origin": "http://evil.example"}).status_code == 403
    assert client.post("/v1/apply", json={"proposal_id": pid_, "confirm": False}, headers=H).status_code == 422
    assert client.post("/v1/apply", json={"proposal_id": pid_}, headers=H).status_code == 422
    assert client.post("/v1/apply", json={"proposal_id": "x" * 20, "confirm": True}, headers=H).status_code == 404
    assert (repo / "a.py").read_bytes() == OLD.encode()
    # the unconfirmed attempts did not consume the proposal
    assert client.post("/v1/apply", json=body, headers=H).status_code == 200


def test_apply_reports_a_changed_file_without_writing(api):
    client, pid, repo = api
    pid_, _ = propose_id(client, pid)
    (repo / "a.py").write_bytes(b"def f():\n    return 41\n")
    r = client.post("/v1/apply", json={"proposal_id": pid_, "confirm": True}, headers=H)
    assert r.status_code == 200 and r.json()["ok"] is False
    assert "changed since the proposal" in r.json()["errors"][0]
    assert (repo / "a.py").read_bytes() == b"def f():\n    return 41\n"

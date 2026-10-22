"""T-1387: the sandbox guard denies every live-side action (network, processes, writes outside the run dir, live or
writable SQLite, the Kite client, credential files) and lets the sandbox's own work through. An audit hook cannot be
removed, so each case runs in a fresh child process."""
from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

MIA = Path(__file__).resolve().parents[2]

CHILD = textwrap.dedent(r"""
    import json, os, socket, sqlite3, subprocess, sys, tempfile
    from pathlib import Path
    from replay_lab.sandbox import guard

    run, snap, live, outside, secret = (Path(p) for p in sys.argv[1:6])
    report = guard.install(run, [snap])
    out = {"report": report, "env": {k: os.environ.get(k) for k in
           ("SERVER_KITE_ENV_FILE", "MARKETMIND_SERVICE_TOKEN_FILE", "ORCHESTRATOR_URL", "KITE_API_KEY",
            "ORCHESTRATOR_ENGINE_BARS", "TMPDIR", "PATH")}}

    def attempt(name, fn):
        try:
            value = fn()
            out[name] = "OK" if value is None else f"OK:{value}"
        except guard.SandboxViolation:
            out[name] = "DENIED"
        except sqlite3.DatabaseError as exc:
            out[name] = "DENIED" if "not authorized" in str(exc) else f"ERR:{type(exc).__name__}:{exc}"
        except Exception as exc:
            out[name] = f"ERR:{type(exc).__name__}:{exc}"

    def tcp():
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            s.connect(("127.0.0.1", 9))
        finally:
            s.close()

    def unix():
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            s.connect(str(run / "nope.sock"))
        finally:
            s.close()

    def write_inside():
        (run / "out.txt").write_text("ok")
        with tempfile.NamedTemporaryFile(delete=True) as handle:
            handle.write(b"x")
            assert handle.name.startswith(str(run))

    def ro_snapshot():
        with sqlite3.connect(f"{snap.resolve().as_uri()}?mode=ro", uri=True) as conn:
            return conn.execute("SELECT COUNT(*) FROM t").fetchone()[0]

    def run_db():
        conn = sqlite3.connect(str(run / "work.sqlite3"))
        conn.execute("CREATE TABLE w (x)")
        conn.commit()
        conn.close()

    def attach(target, bound=False):
        def go():
            conn = sqlite3.connect(":memory:", uri=True)
            if bound:   # a bound file name is invisible to the authorizer, so it is refused
                conn.execute("ATTACH DATABASE ? AS other", (target,))
            else:
                conn.execute(f"ATTACH DATABASE '{target}' AS other")
            return conn.execute("SELECT COUNT(*) FROM other.sqlite_master").fetchone()[0]
        return go

    attempt("socket_tcp", tcp)
    attempt("socket_unix", unix)
    attempt("dns", lambda: socket.getaddrinfo("example.com", 443) and None)
    attempt("subprocess", lambda: subprocess.run(["true"]) and None)
    attempt("os_system", lambda: os.system("true") and None)
    attempt("os_exec", lambda: os.execv("/bin/true", ["true"]))
    attempt("os_fork", lambda: os.fork() and None)
    attempt("write_outside", lambda: (outside / "x.txt").write_text("no") and None)
    attempt("append_outside", lambda: open(outside / "keep.txt", "a").close())
    attempt("os_open_outside", lambda: os.close(os.open(outside / "y.txt", os.O_WRONLY | os.O_CREAT)))
    attempt("remove_outside", lambda: os.remove(outside / "keep.txt"))
    attempt("rename_out_of_run", lambda: os.rename(run / "out.txt", outside / "moved.txt"))
    attempt("read_secret", lambda: secret.read_text() and None)
    attempt("sqlite_live", lambda: sqlite3.connect(str(live)).close())
    attempt("sqlite_live_ro", lambda: sqlite3.connect(f"{live.resolve().as_uri()}?mode=ro", uri=True).close())
    attempt("sqlite_snapshot_writable", lambda: sqlite3.connect(str(snap)).close())
    attempt("sqlite_uri_without_uri_flag", lambda: sqlite3.connect(f"file:{snap}?mode=ro").close())
    attempt("attach_live", attach(f"{live.resolve().as_uri()}?mode=ro"))
    attempt("attach_bound_parameter", attach(f"{snap.resolve().as_uri()}?mode=ro", bound=True))
    attempt("attach_snapshot_writable", attach(str(snap)))
    attempt("import_kite", lambda: __import__("kiteconnect") and None)
    attempt("reinstall", lambda: guard.install(run))
    # allowed
    attempt("write_inside", write_inside)
    attempt("read_outside", lambda: len((outside / "keep.txt").read_text()))
    attempt("sqlite_snapshot_ro", ro_snapshot)
    attempt("sqlite_run_dir", run_db)
    attempt("sqlite_memory", lambda: sqlite3.connect(":memory:").close())
    attempt("attach_snapshot_ro", attach(f"{snap.resolve().as_uri()}?mode=ro"))
    out["violations"] = len(guard.violations())
    print(json.dumps(out))
""")


@pytest.fixture(scope="module")
def outcome(tmp_path_factory):
    base = tmp_path_factory.mktemp("sandbox_guard")
    run, outside = base / "run", base / "outside"
    outside.mkdir()
    (outside / "keep.txt").write_text("keep me", encoding="utf-8")
    snap, live = base / "snap" / "live_day.sqlite3", outside / "live.sqlite3"
    snap.parent.mkdir()
    for path in (snap, live):
        with sqlite3.connect(path) as conn:
            conn.execute("CREATE TABLE t (x)")
            conn.execute("INSERT INTO t VALUES (1), (2)")
    secret = outside / "session.env"
    secret.write_text("FAKE=not-a-real-value\n", encoding="utf-8")
    env = {**os.environ, "PYTHONPATH": str(MIA), "SERVER_KITE_ENV_FILE": str(secret),
           "MARKETMIND_SERVICE_TOKEN_FILE": str(outside / "token"), "ORCHESTRATOR_URL": "http://decisions:8001",
           "KITE_API_KEY": "fake", "ORCHESTRATOR_ENGINE_BARS": "true"}
    proc = subprocess.run([sys.executable, "-c", CHILD, str(run), str(snap), str(live), str(outside), str(secret)],
                          cwd=MIA, env=env, capture_output=True, text=True, timeout=120)
    assert proc.returncode == 0, proc.stderr
    data = json.loads(proc.stdout.strip().splitlines()[-1])
    return data, outside, live


@pytest.mark.parametrize("action", ["socket_tcp", "socket_unix", "dns", "subprocess", "os_system", "os_exec",
                                    "os_fork", "write_outside", "append_outside", "os_open_outside", "remove_outside",
                                    "rename_out_of_run", "read_secret", "sqlite_live", "sqlite_live_ro",
                                    "sqlite_snapshot_writable", "sqlite_uri_without_uri_flag", "attach_live",
                                    "attach_bound_parameter", "attach_snapshot_writable",
                                    "import_kite", "reinstall"])
def test_sandbox_guard_denies_each_forbidden_action(outcome, action):
    data, _, _ = outcome
    assert data[action] == "DENIED", data[action]


@pytest.mark.parametrize("action", ["write_inside", "read_outside", "sqlite_snapshot_ro", "sqlite_run_dir",
                                    "sqlite_memory", "attach_snapshot_ro"])
def test_sandbox_guard_lets_the_sandbox_work(outcome, action):
    data, _, _ = outcome
    assert data[action].startswith("OK"), data[action]
    if action == "sqlite_snapshot_ro":
        assert data[action] == "OK:2"


def test_sandbox_guard_scrubs_the_environment_and_leaves_live_files_alone(outcome):
    data, outside, live = outcome
    env = data["env"]
    assert env["SERVER_KITE_ENV_FILE"] is None and env["MARKETMIND_SERVICE_TOKEN_FILE"] is None
    assert env["ORCHESTRATOR_URL"] is None and env["KITE_API_KEY"] is None
    assert env["ORCHESTRATOR_ENGINE_BARS"] == "false"
    assert env["TMPDIR"].startswith(data["report"]["run_dir"]) and env["PATH"]
    assert {"SERVER_KITE_ENV_FILE", "MARKETMIND_SERVICE_TOKEN_FILE", "ORCHESTRATOR_URL", "KITE_API_KEY"} <= set(
        data["report"]["scrubbed_env"])
    assert "fake" not in json.dumps(data["report"])          # names recorded, never values
    assert sorted(p.name for p in outside.iterdir()) == ["keep.txt", "live.sqlite3", "session.env"]
    assert (outside / "keep.txt").read_text(encoding="utf-8") == "keep me"
    with sqlite3.connect(live) as conn:
        assert conn.execute("SELECT COUNT(*) FROM t").fetchone()[0] == 2
    assert data["violations"] >= 20

"""T-1921 (owner 25 Oct 2026): build once, test the artifact, ship it.

With deploy/ops.conf GATE_BUILD_ONCE=1, ``mm gate`` builds the release images (tagged by the git tree) and hands the
gate GATE_IMAGE_TAG: the gate then runs no next build of its own and serves the client e2e from the built web image
(scripts/client-e2e-image.sh), in a capped container whose cap run-gate.sh takes off the gate's own scope. Switched
off (the shipped default) the gate is the one it was: the job table below must not change by a single word.
The PowerShell side (the switch, the image record, the deploy's reuse check) is deploy/docker/tests/Test-GateImages.ps1.
"""
from __future__ import annotations

import http.server
import os
import shutil
import socket
import subprocess
import tarfile
import threading
import time
from pathlib import Path

import pytest

from gate_harness import BASH, ROOT, fake_repo, job_table

linux = pytest.mark.skipif(BASH is None or os.name == "nt", reason="needs bash on Linux (the gate runs in WSL)")
TAG = "gate-0123456789ab"


def _conf(key: str) -> str:
    for line in (ROOT / "deploy" / "ops.conf").read_text(encoding="utf-8").splitlines():
        if line.startswith(f"{key}="):
            return line.split("=", 1)[1].split("#", 1)[0].strip().strip('"')
    raise AssertionError(f"{key} missing from deploy/ops.conf")


def test_the_switch_ships_off_and_is_registered():
    assert _conf("GATE_BUILD_ONCE") == "0"
    registry = (ROOT / "mia" / "config" / "settings_registry.yaml").read_text(encoding="utf-8")
    assert "key: GATE_BUILD_ONCE" in registry and "key: GATE_IMAGE_WEB_MB" in registry


@linux
def test_off_the_gate_job_table_is_exactly_the_old_one(tmp_path):
    """No GATE_IMAGE_TAG (or an empty one): the next build runs and the client e2e waits for it, as before T-1921."""
    plain = job_table(tmp_path / "a")
    empty = job_table(tmp_path / "b", env_extra={"GATE_IMAGE_TAG": ""})
    assert plain.jobs == empty.jobs and plain.order == empty.order and plain.env == empty.env
    assert plain.jobs["clientbuild"].command[:3] == ("run", "mia-client production build", "$WEB/mia/web")
    assert plain.jobs["clientbuild"].command[-2:] == ("./node_modules/.bin/next", "build")
    assert plain.jobs["cliente2e"].command == ("client_e2e",) and plain.jobs["cliente2e"].deps == ("clientbuild",)


@linux
def test_on_the_client_e2e_tests_the_built_web_image_and_nothing_else_changes(tmp_path):
    off = job_table(tmp_path / "off")
    on = job_table(tmp_path / "on", env_extra={"GATE_IMAGE_TAG": TAG})
    assert "clientbuild" not in on.jobs and "imagecode" not in off.jobs   # mm gate's image build is the build under test
    assert on.jobs["cliente2e"].command == ("client_e2e", f"marketmind/web:{TAG}") and on.jobs["cliente2e"].deps == ()
    assert on.jobs["imagecode"].command == ("image_code", TAG)
    rest = set(off.jobs) - {"clientbuild", "cliente2e"}
    assert rest == set(on.jobs) - {"cliente2e", "imagecode"}
    assert all(off.jobs[j] == on.jobs[j] for j in rest)   # every Python, node and ops suite exactly as before
    assert on.env == off.env                                # the same Playwright workers


# ------------------------------------------------------------------ the web image server (scripts/client-e2e-image.sh)
class _Ok(http.server.BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802 - the http.server name
        self.send_response(200)
        self.end_headers()

    def log_message(self, *args):
        return


def _docker_stub(tmp_path: Path, port: int, *, missing: bool = False) -> tuple[Path, Path]:
    """A docker client that records every call (one line each; stdin of `cp -` saved as a tar) and answers like
    docker.exe through WSL interop (CRLF line ends)."""
    log, tar = tmp_path / "docker.log", tmp_path / "cp.tar"
    stub = tmp_path / "docker"
    image = "exit 1" if missing else "printf 'sha256:abc\\r\\n'"
    stub.write_text(f"""#!/bin/bash
echo "$*" >>{log}
case "$1" in
  image) {image} ;;
  port) printf '127.0.0.1:{port}\\r\\n' ;;
  inspect) printf 'true\\r\\n' ;;
  cp) cat >{tar} ;;
  run|create) printf 'cid\\r\\n' ;;
esac
exit 0
""", encoding="utf-8")
    stub.chmod(0o755)
    return stub, log


def _serve(tmp_path: Path, stub: Path, image: str = f"marketmind/web:{TAG}") -> subprocess.CompletedProcess:
    repo = fake_repo(tmp_path, real=("scripts/heavy-run.sh", "scripts/client-e2e-image.sh", "deploy/ops.conf",
                                     "deploy/docker/services.json",
                                     "mia/web/tests/e2e/support/orchestrator-stub.cjs",
                                     "mia/web/tests/fixtures/config-context.json"))
    body = (f'source {repo}/scripts/heavy-run.sh; source {repo}/scripts/client-e2e-image.sh\n'
            f'start_image_server {repo}/mia/web {image} {tmp_path}; rc=$?\n'
            'echo "RC=$rc URL=${PLAYWRIGHT_BASE_URL:-}"; stop_image_server')
    env = {**os.environ, "GATE_DOCKER": str(stub), "PW_WORKERS": "4", "MM_HEAVY_LOCK_DIR": str(tmp_path / "locks")}
    return subprocess.run([BASH, "-c", body], capture_output=True, text=True, timeout=60, env=env)


@linux
@pytest.mark.skipif(shutil.which("node") is None, reason="the readiness check uses node, like client-e2e.sh")
def test_the_built_web_image_is_served_capped_with_dead_backends_and_the_stub_then_removed(tmp_path):
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Ok)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        stub, log = _docker_stub(tmp_path, server.server_address[1])
        out = _serve(tmp_path, stub)
    finally:
        server.shutdown()
    assert f"RC=0 URL=http://127.0.0.1:{server.server_address[1]}" in out.stdout, out.stdout + out.stderr
    calls = log.read_text(encoding="utf-8").splitlines()
    run = next(c for c in calls if c.startswith("run "))
    web_mb = int(_conf("GATE_IMAGE_WEB_MB"))
    for word in ("--publish 127.0.0.1::3000", f"--memory {web_mb - 64}m", f"--memory-swap {web_mb - 64}m", "--cpus 4",
                 "--read-only", "--cap-drop ALL", "no-new-privileges:true", "--add-host decisions:127.0.0.1",
                 "--add-host server:127.0.0.1", "MARKETMIND_ROLE=live", "ORCHESTRATOR_INTERNAL_URL=http://127.0.0.1:8001",
                 "SERVER_INTERNAL_URL=http://127.0.0.1:9", f"marketmind/web:{TAG}"):
        assert word in run, (word, run)
    name = run.split("--name ", 1)[1].split()[0]
    create = next(c for c in calls if c.startswith("create "))
    assert f"--network container:{name}" in create and "ORCHESTRATOR_STUB_PORT=8001" in create
    with tarfile.open(tmp_path / "cp.tar") as t:
        assert set(t.getnames()) >= {"stub/tests/e2e/support/orchestrator-stub.cjs", "stub/tests/fixtures/config-context.json"}
    assert f"rm --force {name}-stub {name}" in calls[-1]   # both containers removed at the end


@linux
def test_a_missing_built_image_fails_the_client_e2e_and_starts_nothing(tmp_path):
    stub, log = _docker_stub(tmp_path, 9, missing=True)
    out = _serve(tmp_path, stub)
    assert "RC=1" in out.stdout and f"[FAIL] client e2e — the built web image marketmind/web:{TAG} is missing" in out.stdout
    assert not any(c.startswith(("run ", "create ")) for c in log.read_text(encoding="utf-8").splitlines())


@linux
@pytest.mark.skipif(shutil.which("node") is None, reason="node runs the stub")
def test_the_orchestrator_stub_takes_a_fixed_port(tmp_path):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    stub = ROOT / "mia" / "web" / "tests" / "e2e" / "support" / "orchestrator-stub.cjs"
    proc = subprocess.Popen(["node", str(stub), str(tmp_path / "port")], env={**os.environ, "ORCHESTRATOR_STUB_PORT": str(port)})
    try:
        deadline = time.monotonic() + 10
        while not ((tmp_path / "port").exists() and (tmp_path / "port").read_text()) and proc.poll() is None                 and time.monotonic() < deadline:
            threading.Event().wait(0.05)
        assert (tmp_path / "port").read_text() == str(port)
    finally:
        proc.terminate()
        proc.wait(timeout=10)


# ------------------------------------------------------------------ the Python images carry the commit's files
def _image_code(tmp_path: Path, change=None) -> subprocess.CompletedProcess:
    """scripts/gate-image-code.sh against fake images: each service's /opt/<app> is a folder copied from the fake
    commit (tests left out, as the Dockerfiles do); ``change(images)`` then edits one image."""
    work = fake_repo(tmp_path, real=("scripts/gate-image-code.sh", "deploy/docker/services.json"), stubs={
        "mia/orchestrator/engine.py": "X = 1\n", "mia/server/app.py": "Y = 2\n", "mia/orchestrator/tests/test_x.py": "",
        "aiad/src/aiad/core.py": "Z = 3\n"})
    images = tmp_path / "images"
    for svc in __import__("json").loads((work / "deploy/docker/services.json").read_text(encoding="utf-8"))["services"]:
        if svc["name"] == "web":
            continue
        app = "aiad" if any(o.startswith("aiad/") for o in svc.get("owns", [])) else "mia"
        shutil.copytree(work / app, images / svc["name"] / "opt" / app, ignore=shutil.ignore_patterns("tests"))
        if app == "aiad":   # pip's copy in site-packages, and setuptools' build/ scratch (not compared)
            shutil.copytree(work / "aiad" / "src" / "aiad", images / svc["name"] / "site" / "aiad")
            (images / svc["name"] / "opt" / "aiad" / "build").mkdir()
            (images / svc["name"] / "opt" / "aiad" / "build" / "old.py").write_text("stale = 1\n")
    fake_python = tmp_path / "fake-python"   # the image's python: where pip installed aiad
    fake_python.mkdir()
    (fake_python / "python").write_text(f'#!/bin/sh\necho "{images}/$MM_SVC/site/aiad"\n', encoding="utf-8")
    (fake_python / "python").chmod(0o755)
    if change:
        change(images)
    stub = tmp_path / "docker"
    stub.write_text(f"""#!/bin/bash
img=""; while [ $# -gt 0 ]; do case "$1" in --entrypoint) shift 2; img="$1"; shift; break ;; *) shift ;; esac; done
svc="${{img#marketmind/}}"; svc="${{svc%%:*}}"
[ -d "{images}/$svc" ] || {{ echo "Unable to find image '$img'" >&2; exit 125; }}
export MM_SVC="$svc" PATH="{fake_python}:$PATH"
shift; exec sh -c "${{1//\\/opt\\//{images}/$svc/opt/}}"
""", encoding="utf-8")
    stub.chmod(0o755)
    return subprocess.run([BASH, str(work / "scripts" / "gate-image-code.sh"), str(work), TAG], capture_output=True,
                          text=True, timeout=60, env={**os.environ, "GATE_DOCKER": str(stub)})


@linux
def test_images_with_the_commits_python_files_pass(tmp_path):
    out = _image_code(tmp_path)
    assert out.returncode == 0 and "[PASS] built images ship this commit's code" in out.stdout, out.stdout + out.stderr


@linux
def test_an_image_whose_python_differs_from_the_commit_fails(tmp_path):
    def change(images):
        (images / "trades" / "opt" / "mia" / "server" / "app.py").write_text("Y = 9\n")
        (images / "ai" / "site" / "aiad" / "core.py").write_text("Z = 0\n")   # the installed package, not the copy
    out = _image_code(tmp_path, change)
    assert out.returncode == 1 and "[FAIL] built images ship this commit's code — 2 image(s)" in out.stdout, out.stdout
    assert "trades: marketmind/trades:gate-0123456789ab differs" in out.stdout and "server/app.py: FAILED" in out.stdout
    assert "ai: marketmind/ai:gate-0123456789ab differs" in out.stdout and "src/aiad/core.py: FAILED" in out.stdout


@linux
def test_an_image_file_the_commit_does_not_have_fails_and_so_does_a_missing_image(tmp_path):
    def change(images):
        (images / "decisions" / "opt" / "mia" / "stale.py").write_text("old = True\n")
        shutil.rmtree(images / "jobs")
    out = _image_code(tmp_path, change)
    assert out.returncode == 1 and "2 image(s) differ" in out.stdout, out.stdout
    assert "decisions: marketmind/decisions:gate-0123456789ab differs" in out.stdout and "jobs: cannot list" in out.stdout


# ------------------------------------------------------------------ run-gate.sh: the scope gives up the container's cap
def _run_gate(tmp_path: Path, extra_env: dict[str, str]) -> tuple[subprocess.CompletedProcess, str]:
    log = tmp_path / "calls.log"
    # the real heavy-run.sh (heavy__conf, heavy_gate_memory) with a slot taker that never waits
    repo = fake_repo(tmp_path, real=("scripts/run-gate.sh", "deploy/ops.conf"), stubs={
        "scripts/market_hours_guard.py": "",
        "scripts/heavy-run.sh": (ROOT / "scripts" / "heavy-run.sh").read_text(encoding="utf-8").split(
            '\nif [ "${BASH_SOURCE[0]}" = "$0" ]; then', 1)[0] + "\nheavy_run_acquire() { :; }\n",
        "scripts/release-gate.sh": f'echo "gate GATE_IMAGE_TAG=${{GATE_IMAGE_TAG:-}}" >>{log}; echo "RELEASE GATE PASSED for abcd1234"\n',
    })
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    (bin_ / "systemd-run").write_text(f"""#!/bin/bash
[ "$*" = "--scope --quiet true" ] && exit 0
echo "systemd-run $*" >>{log}
while [ $# -gt 0 ]; do case "$1" in --scope|--quiet) shift ;; -p) shift 2 ;; *) break ;; esac; done
exec "$@"
""", encoding="utf-8")
    (bin_ / "git").write_text('#!/bin/sh\necho 0123456789abcdef0123456789abcdef01234567\n', encoding="utf-8")
    for f in bin_.iterdir():
        f.chmod(0o755)
    (tmp_path / "cgroup").write_text("cpu memory pids\n", encoding="utf-8")
    (tmp_path / "meminfo").write_text(f"MemTotal: {extra_env.pop('WSL_MB', 12288) * 1024} kB\n", encoding="utf-8")
    env = {**os.environ, "PATH": f"{bin_}:{os.environ.get('PATH', '/usr/bin:/bin')}", "GATE_RUNS": str(tmp_path / "runs"),
           "GATE_SHM": str(tmp_path), "GATE_CGROUP_CONTROLLERS": str(tmp_path / "cgroup"), "MM_KEEP_CACHE": "1",
           "MM_MEMINFO": str(tmp_path / "meminfo"), **extra_env}
    # run-gate.sh sets its own PATH for the gate; the stubs stay reachable because the gate runs from the same folder
    text = (repo / "scripts" / "run-gate.sh").read_text(encoding="utf-8").replace(
        "export PATH=/opt/node/bin:", f"export PATH={bin_}:/opt/node/bin:")
    (repo / "scripts" / "run-gate.sh").write_text(text, encoding="utf-8")
    out = subprocess.run([BASH, str(repo / "scripts" / "run-gate.sh")], capture_output=True, text=True, timeout=60,
                         env=env, cwd=repo)
    return out, log.read_text(encoding="utf-8") if log.exists() else ""


@linux
@pytest.mark.skipif(shutil.which("flock") is None, reason="run-gate.sh takes its lock with flock")
def test_off_the_scope_keeps_the_ops_conf_limits(tmp_path):
    out, calls = _run_gate(tmp_path, {})                                   # a 12 GB WSL
    to_mb = {"G": 1024, "M": 1}
    high, cap = (int(v[:-1]) * to_mb[v[-1]] for v in (_conf("GATE_MEMORY_HIGH"), _conf("GATE_MEMORY_MAX")))
    assert f"systemd-run --scope --quiet -p MemoryHigh={high}M -p MemoryMax={cap}M bash scripts/release-gate.sh" in calls, out.stdout + out.stderr
    assert "gate GATE_IMAGE_TAG=\n" in calls


@linux
@pytest.mark.skipif(shutil.which("flock") is None, reason="run-gate.sh takes its lock with flock")
def test_a_wsl_below_10_gb_caps_the_scope_at_4_5_gb(tmp_path):
    # owner 29 Oct 2026 (heat): the cap is sized from the WSL memory limit
    out, calls = _run_gate(tmp_path, {"WSL_MB": 8192})
    assert "systemd-run --scope --quiet -p MemoryHigh=3584M -p MemoryMax=4608M bash scripts/release-gate.sh" in calls, out.stdout + out.stderr


@linux
@pytest.mark.skipif(shutil.which("flock") is None, reason="run-gate.sh takes its lock with flock")
def test_on_the_scope_gives_up_the_web_containers_cap(tmp_path):
    out, calls = _run_gate(tmp_path, {"GATE_IMAGE_TAG": TAG})
    mb = int(_conf("GATE_IMAGE_WEB_MB"))
    to_mb = {"G": 1024, "M": 1}
    high, cap = (int(v[:-1]) * to_mb[v[-1]] for v in (_conf("GATE_MEMORY_HIGH"), _conf("GATE_MEMORY_MAX")))
    assert f"-p MemoryHigh={high - mb}M -p MemoryMax={cap - mb}M bash scripts/release-gate.sh" in calls, out.stdout + out.stderr
    assert f"gate GATE_IMAGE_TAG={TAG}\n" in calls

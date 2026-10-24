"""T-979 / owner 24 Oct 2026: the release gate checks every image's COPY sources against the deploy's own build context.

17 Oct: gate 23ec67ad passed, then the web image failed to build (desk-format.js was not copied into it), because the
gate's next builds ran on the full tree, not on the context the compose build stages see. Until 24 Oct the gate built all
7 images to catch that (minutes, GBs of build cache, and the deploy built them again). Now the gate unpacks the commit's
deploy context with deploy/docker/run-docker.sh `context` and scripts/docker_context_check.py fails when any COPY / ADD
source of any compose image is missing from it: the same defect, caught in seconds, without Docker. These tests run the
gate's job (the block between its T-979 markers) on a fixture repository whose second commit drops a COPY source."""
from __future__ import annotations

import importlib.util
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
GATE_PATH = ROOT / "scripts" / "release-gate.sh"
GATE = GATE_PATH.read_text(encoding="utf-8")
RUNNER = ROOT / "deploy" / "docker" / "run-docker.sh"
CHECK = ROOT / "scripts" / "docker_context_check.py"
BASH = shutil.which("bash")
linux = pytest.mark.skipif(BASH is None or os.name == "nt", reason="needs bash on Linux (the gate runs in WSL)")
pytestmark = pytest.mark.usefixtures("git_sandbox")   # T-1628: git runs only in a sandboxed environment

_spec = importlib.util.spec_from_file_location("docker_context_check", CHECK)
dcc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(dcc)

COMPOSE = """x-python: &python
  build:
    context: ${MARKETMIND_DOCKER_CONTEXT:?Run Run-Docker.ps1 first}/mia
    dockerfile_inline: |
      FROM python:3.11-slim
      COPY requirements/runtime.lock.txt /tmp/runtime.lock.txt
      COPY . /opt/mia
services:
  server:
    <<: *python
  web:
    build:
      context: ${MARKETMIND_DOCKER_CONTEXT:?Run Run-Docker.ps1 first}/mia
      dockerfile_inline: |
        FROM node:22 AS build
        COPY --chown=node:node web/ ./
        COPY needed.js \\
             /opt/mia/needed.js
        FROM node:22
        COPY --from=build /opt/mia/web /opt/mia/web
  backend:
    image: none
"""

HARNESS = r"""set -uo pipefail
REPO="$1"; COMMIT="$2"; ROOT="$3"; WORK="$ROOT/src"; LOGS="$ROOT/logs"; mkdir -p "$WORK" "$LOGS"
git -C "$REPO" archive "$COMMIT" | tar -x -C "$WORK"
FAILED_FILE="$ROOT/failed"; : >"$FAILED_FILE"
fail() { echo "$1" >>"$FAILED_FILE"; }
job() { echo "REGISTERED $*"; }
eval "$(sed -n '/^# --- T-979 docker context: begin/,/^# --- T-979 docker context: end/p' "$GATE_SCRIPT")"
docker_context
"""


def _git(repo, *args):
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
                   check=True, capture_output=True)


@pytest.fixture()
def fixture(tmp_path):
    repo = tmp_path / "repo"
    for rel, text in {"mia/needed.js": "module.exports = 1;\n", "mia/app.py": "print('x')\n",
                      "mia/requirements/runtime.lock.txt": "pyyaml==6.0\n", "mia/web/package.json": "{}\n",
                      "aiad/src/aiad/__init__.py": "", "aiad/pyproject.toml": "[project]\nname='aiad'\n",
                      "aiad/requirements/runtime.lock.txt": "fixture==1.0\n",   # T-1772: in every commit's context
                      "docs/designs/ux-register.json": "{}\n", "deploy/docker/compose.yaml": COMPOSE}.items():
        (repo / rel).parent.mkdir(parents=True, exist_ok=True)
        (repo / rel).write_text(text, encoding="utf-8")
    shutil.copy(RUNNER, repo / "deploy" / "docker" / "run-docker.sh")
    (repo / "scripts").mkdir()
    shutil.copy(CHECK, repo / "scripts" / "docker_context_check.py")
    _git(repo, "init", "-q")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "good")
    good = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    _git(repo, "rm", "-q", "mia/needed.js")
    _git(repo, "commit", "-q", "-m", "a COPY source is missing")
    bad = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    harness = tmp_path / "harness.sh"
    harness.write_text(HARNESS, encoding="utf-8")
    return {"tmp": tmp_path, "repo": repo, "good": good, "bad": bad, "harness": harness}


def run_job(fx, commit, name):
    gate_root = fx["tmp"] / name
    gate_root.mkdir()
    env = {**os.environ, "GATE_SCRIPT": str(GATE_PATH), "MIA_PY": sys.executable,
           "GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "safe.directory", "GIT_CONFIG_VALUE_0": "*"}
    result = subprocess.run([BASH, str(fx["harness"]), str(fx["repo"]), commit, str(gate_root)], capture_output=True,
                            text=True, env=env, timeout=120)
    return result, (gate_root / "failed").read_text().split()


def test_job_is_registered_cheap_and_reports_in_the_failed_list():
    assert 'job dockerctx 1 "" "docker context (COPY sources in the deploy context)" docker_context' in GATE
    # no image is built, tagged or removed by the gate any more (the deploy builds them; mm.ps1 needs this gate's log)
    for gone in ("compose --project-name", "image rm", "GATE_DOCKER", "docker_find"):
        assert gone not in GATE, gone
    assert 'for id in "${FAIL_ORDER[@]}" "${ORDER[@]}"; do' in GATE


@linux
def test_the_deploy_context_with_every_copy_source_passes(fixture):
    result, failed = run_job(fixture, fixture["good"], "good")
    assert result.returncode == 0, result.stderr
    assert failed == [], result.stdout
    assert "[PASS] docker context — every COPY source of 2 images is in the deploy context" in result.stdout


@linux
def test_a_missing_copy_source_fails_the_gate(fixture):
    result, failed = run_job(fixture, fixture["bad"], "bad")
    assert failed == ["docker-context"], result.stdout
    assert "[FAIL] docker context" in result.stdout and "web: COPY source(s) missing" in result.stdout
    assert "needed.js" in result.stdout


def test_copy_sources_skip_stage_copies_and_flags():
    text = ("FROM a AS build\nCOPY --chown=node:node --chmod=644 web/package.json web/package-lock.json ./\n"
            "COPY --from=build /x /y\nADD [\"conf/a.yaml\", \"/etc/a.yaml\"]\nCOPY one.js \\\n  /dest/\nRUN echo COPY no\n")
    assert dcc.copy_sources(text) == ["web/package.json", "web/package-lock.json", "conf/a.yaml", "one.js"]


def test_the_real_compose_file_names_only_sources_the_repository_has(tmp_path):
    # the working tree stands in for the deploy context (a superset of it): a typo in a COPY line fails here at once
    ctx = tmp_path / "ctx"
    ctx.mkdir()
    (ctx / "aiad").symlink_to(ROOT / "aiad", target_is_directory=True)
    # T-1749: the deploy context's mia/docs also holds docs/BOARD.md (Run-Docker.ps1 / run-docker.sh copy it there)
    (ctx / "mia").mkdir()
    for entry in (ROOT / "mia").iterdir():
        if entry.name != "docs":
            (ctx / "mia" / entry.name).symlink_to(entry, target_is_directory=entry.is_dir())
    (ctx / "mia" / "docs").mkdir()
    (ctx / "mia" / "docs" / "BOARD.md").symlink_to(ROOT / "docs" / "BOARD.md")
    bad, lines = dcc.check(str(ROOT / "deploy" / "docker" / "compose.yaml"), str(ctx))
    assert bad == 0, lines
    assert len(lines) >= 7, lines   # every service image (web, server, decisions, trades, market-data, live-signals, jobs, ai)


@linux
def test_runner_context_action_takes_a_ref_and_every_other_command_is_gone(fixture):
    # T-1527 (owner 24 Oct): run-docker.sh is cut to `context`; the old Linux deploy commands are refused, not run
    base = fixture["tmp"] / "contexts"
    env = {**os.environ, "MARKETMIND_CONTEXT_BASE": str(base)}
    runner = fixture["repo"] / "deploy" / "docker" / "run-docker.sh"
    out = subprocess.run([BASH, str(runner), "context", "--ref", fixture["good"]], capture_output=True, text=True,
                         env=env, timeout=60)
    assert out.returncode == 0, out.stderr
    assert out.stdout.strip() == str(base / fixture["good"])
    for gone in ("build", "up", "rollback", "down", "plan", "prepare", "kite-redirect", "ps", "logs", "status"):
        refused = subprocess.run([BASH, str(runner), gone], capture_output=True, text=True, env=env, timeout=60)
        assert refused.returncode != 0 and "only 'context' is left" in refused.stderr, (gone, refused.stderr)
    assert sorted(p.name for p in base.iterdir()) == [fixture["good"]]


def test_the_retired_ai_web_page_is_gone_from_the_stack_and_the_ai_session_routes_stay_loopback():
    # T-1225 (owner 22 Oct): the AI screens are MIA pages under /ai; the ai-web container (:3100) and its source are
    # retired, and the ai service no longer opens its browser-session routes to a compose service name.
    compose = (ROOT / "deploy" / "docker" / "compose.yaml").read_text(encoding="utf-8")
    assert "\n  ai-web:\n" not in compose and "3100" not in compose
    assert "AIAD_SESSION_SERVICE_HOST" not in compose
    assert not (ROOT / "aiad" / "apps").exists()
    for script in ("run-docker.sh", "Run-Docker.ps1", "context-paths.txt"):
        assert "aiad/apps/web" not in (ROOT / "deploy" / "docker" / script).read_text(encoding="utf-8"), script

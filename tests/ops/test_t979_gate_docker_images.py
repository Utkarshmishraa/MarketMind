"""T-979: the release gate builds every image in deploy/docker/compose.yaml from the deploy's own build context.

17 Oct: gate 23ec67ad passed, then the client image failed to build (desk-format.js was not copied into it), because the
gate's next builds ran on the full tree, not on the context the compose build stages see. These tests run the gate's
docker job (the block between its T-979 markers) against a fixture repository and a fake `docker` that records every
call and fails a build whose context lacks a file, like a COPY with a missing source. No real Docker is reached: the
Docker Desktop socket and docker.exe probes are switched off."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
GATE_PATH = ROOT / "scripts" / "release-gate.sh"
GATE = GATE_PATH.read_text(encoding="utf-8")
RUNNER = ROOT / "deploy" / "docker" / "run-docker.sh"
BASH = shutil.which("bash")
pytestmark = pytest.mark.skipif(BASH is None or os.name == "nt", reason="needs bash on Linux (the gate runs in WSL)")

FAKE_DOCKER = r"""#!/usr/bin/env bash
# records argv and the compose variables; `build` fails when the context lacks mia/needed.js (a COPY source)
{ printf 'ARGV'; printf ' %s' "$@"; echo; } >>"$FAKE_LOG"
[ "$1" = version ] && exit "${FAKE_DOCKER_DOWN:-0}"
if [ "$1" = compose ]; then
  case " $* " in
    *" config --images "*) for i in server web live-signals ai; do echo "marketmind/$i:$MARKETMIND_IMAGE_TAG"; done; exit 0 ;;
    *" build "*)
      # like the real CLI: a credsStore whose helper is not on PATH fails the base-image pull
      store="$(sed -n 's/.*"credsStore": *"\([^"]*\)".*/\1/p' "${DOCKER_CONFIG:-$HOME/.docker}/config.json" 2>/dev/null)"
      if [ -n "$store" ] && ! command -v "docker-credential-$store" >/dev/null; then
        echo "ERROR: error getting credentials - err: exec: \"docker-credential-$store\": executable file not found in \$PATH"; exit 1
      fi
      echo "ENV tag=$MARKETMIND_IMAGE_TAG ctx=$MARKETMIND_DOCKER_CONTEXT par=$COMPOSE_PARALLEL_LIMIT sha=$MARKETMIND_BUILD_SHA" >>"$FAKE_LOG"
      [ -f "$MARKETMIND_DOCKER_CONTEXT/mia/needed.js" ] || { echo 'ERROR: failed to compute cache key: "/needed.js": not found'; exit 17; }
      exit 0 ;;
  esac
fi
exit 0
"""

HARNESS = r"""set -uo pipefail
REPO="$1"; COMMIT="$2"; ROOT="$3"; WORK="$ROOT/src"; LOGS="$ROOT/logs"; mkdir -p "$WORK" "$LOGS"
git -C "$REPO" archive "$COMMIT" | tar -x -C "$WORK"
FAILED_FILE="$ROOT/failed"; : >"$FAILED_FILE"
fail() { echo "$1" >>"$FAILED_FILE"; }
job() { echo "REGISTERED $*"; }
eval "$(sed -n '/^# --- T-979 docker images: begin/,/^# --- T-979 docker images: end/p' "$GATE_SCRIPT")"
docker_images
"""


def _git(repo, *args):
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
                   check=True, capture_output=True)


@pytest.fixture()
def fixture(tmp_path):
    repo = tmp_path / "repo"
    for rel, text in {"mia/needed.js": "module.exports = 1;\n", "mia/app.py": "print('x')\n",
                      "aiad/src/aiad/__init__.py": "", "aiad/pyproject.toml": "[project]\nname='aiad'\n",
                      "aiad/apps/web/package.json": "{}\n", "aiad/apps/other/never.txt": "not in the context\n",
                      "docs/designs/ux-register.json": "{}\n", "docs/notes.md": "not in the context\n",
                      "deploy/docker/compose.yaml": "services: {}\n"}.items():
        (repo / rel).parent.mkdir(parents=True, exist_ok=True)
        (repo / rel).write_text(text, encoding="utf-8")
    shutil.copy(RUNNER, repo / "deploy" / "docker" / "run-docker.sh")
    _git(repo, "init", "-q")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "good")
    good = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    _git(repo, "rm", "-q", "mia/needed.js")
    _git(repo, "commit", "-q", "-m", "a COPY source is missing")
    bad = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    (fake_bin / "docker").write_text(FAKE_DOCKER, encoding="utf-8")
    (fake_bin / "docker").chmod(0o755)
    harness = tmp_path / "harness.sh"
    harness.write_text(HARNESS, encoding="utf-8")
    return {"tmp": tmp_path, "repo": repo, "good": good, "bad": bad, "bin": fake_bin, "harness": harness}


def run_job(fx, commit, name, **env):
    gate_root = fx["tmp"] / name
    gate_root.mkdir()
    log = fx["tmp"] / f"{name}.docker.log"
    full_env = {**os.environ, "PATH": f"{fx['bin']}:{os.environ['PATH']}", "GATE_SCRIPT": str(GATE_PATH),
                "FAKE_LOG": str(log), "GATE_DOCKER_SOCKETS": "", "GATE_DOCKER_EXE": "", "GATE_MARKET_HOURS": "0",
                "GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "safe.directory", "GIT_CONFIG_VALUE_0": "*"}
    full_env.pop("GATE_DOCKER_PARALLEL", None)
    full_env.pop("GATE_ALLOW_NO_DOCKER", None)
    full_env.update(env)
    result = subprocess.run([BASH, str(fx["harness"]), str(fx["repo"]), commit, str(gate_root)], capture_output=True,
                            text=True, env=full_env, timeout=120)
    failed = (gate_root / "failed").read_text().split()
    calls = log.read_text() if log.exists() else ""
    return result, failed, calls, gate_root


def test_job_is_registered_started_early_and_reports_in_the_failed_list():
    assert 'job dockerimg 2 "" "docker images (compose build from the deploy context)" docker_images' in GATE
    first = re.search(r"^FIRST=\((.*?)\)", GATE, re.S | re.M).group(1).split()
    assert "dockerimg" in first and first.index("dockerimg") < first.index("clientbuild")
    # an id outside FAIL_ORDER still reaches the final line: the failed list walks FAIL_ORDER, then every job
    assert 'for id in "${FAIL_ORDER[@]}" "${ORDER[@]}"; do' in GATE


def test_images_build_from_the_deploy_context_under_a_throwaway_tag_and_touch_nothing_else(fixture):
    result, failed, calls, gate_root = run_job(fixture, fixture["good"], "good")
    sha = fixture["good"]
    assert result.returncode == 0, result.stderr
    assert failed == [], result.stdout
    assert f"[PASS] docker images — 4 images built from the deploy context (tag gate-{sha[:12]})" in result.stdout
    build = [ln for ln in calls.splitlines() if ln.startswith("ARGV compose") and " build " in f"{ln} "]
    assert build == [f"ARGV compose --project-name marketmind-gate --file {gate_root}/src/deploy/docker/compose.yaml "
                     "--progress plain build"]
    ctx = gate_root / "docker-context" / sha
    assert f"ENV tag=gate-{sha[:12]} ctx={ctx} par=4 sha={sha[:8]}" in calls
    # the context is run-docker.sh's (one source of truth with the deploy): mia + AIAD's package + the runtime docs
    assert (ctx / ".source-sha").read_text() == sha
    assert (ctx / "mia" / "needed.js").is_file() and (ctx / "mia" / "docs" / "designs" / "ux-register.json").is_file()
    assert (ctx / "aiad" / "pyproject.toml").is_file()
    # T-1015: the AI app's web page builds from aiad/apps/web; no other AIAD app enters the context
    assert (ctx / "aiad" / "apps" / "web" / "package.json").is_file()
    assert not (ctx / "aiad" / "apps" / "other").exists() and not (ctx / "docs" / "notes.md").exists()
    # afterwards only this run's throwaway tags are removed; never a deploy tag, a container, a volume or the cache
    removed = sorted(ln.split()[-1] for ln in calls.splitlines() if ln.startswith("ARGV image rm"))
    assert removed == sorted(f"marketmind/{i}:gate-{sha[:12]}" for i in ("server", "web", "live-signals", "ai"))
    for verb in (" up", " down", " run ", " start", " stop", " restart", " rm -f", "--force", "prune", " push", ":dev"):
        assert verb not in calls, verb


def test_a_missing_copy_source_fails_the_gate(fixture):
    result, failed, calls, _ = run_job(fixture, fixture["bad"], "bad")
    assert failed == ["docker-images"]
    assert "[FAIL] docker images — docker compose build exited 17" in result.stdout
    assert '"/needed.js": not found' in result.stdout


def test_unreachable_docker_is_a_skip_that_fails_unless_allowed(fixture):
    result, failed, calls, _ = run_job(fixture, fixture["good"], "down", FAKE_DOCKER_DOWN="1")
    assert failed == ["docker-images"]
    assert "SKIPPED: Docker unreachable" in result.stdout and "GATE_ALLOW_NO_DOCKER=1" in result.stdout
    assert "ARGV compose" not in calls
    result, failed, calls, _ = run_job(fixture, fixture["good"], "allowed", FAKE_DOCKER_DOWN="1", GATE_ALLOW_NO_DOCKER="1")
    assert failed == [] and "[SKIP] docker images — Docker unreachable (GATE_ALLOW_NO_DOCKER=1)" in result.stdout


def test_market_hours_build_one_image_at_a_time(fixture):
    _, failed, calls, _ = run_job(fixture, fixture["good"], "market", GATE_MARKET_HOURS="1")
    assert failed == [] and " par=1 " in calls
    # the same market-hours test sizes GATE_JOBS (half the CPUs) and the Docker builds
    assert 'if [ "$GATE_MARKET_HOURS" = 1 ]; then GATE_JOBS=$(( _cpus / 2 ))' in GATE
    assert 'GATE_DOCKER_PARALLEL="${GATE_DOCKER_PARALLEL:-$( [ "$GATE_MARKET_HOURS" = 1 ] && echo 1 || echo 4)}"' in GATE


def test_runner_context_action_takes_a_ref_and_ref_is_refused_elsewhere(fixture):
    env = {**os.environ, "MARKETMIND_HOME": str(fixture["tmp"] / "home"), "PATH": f"{fixture['bin']}:{os.environ['PATH']}",
           "FAKE_LOG": str(fixture["tmp"] / "runner.log")}
    runner = fixture["repo"] / "deploy" / "docker" / "run-docker.sh"
    out = subprocess.run([BASH, str(runner), "context", "--ref", fixture["good"]], capture_output=True, text=True,
                         env=env, timeout=60)
    assert out.returncode == 0, out.stderr
    assert out.stdout.strip() == str(fixture["tmp"] / "home" / "contexts" / fixture["good"])
    assert not (fixture["tmp"] / "runner.log").exists()                       # no docker call
    refused = subprocess.run([BASH, str(runner), "build", "--ref", fixture["good"]], capture_output=True, text=True,
                             env=env, timeout=60)
    assert refused.returncode != 0 and "--ref is only for: context" in refused.stderr


def test_an_unreachable_credential_helper_builds_with_a_gate_config_and_never_reads_the_logins(fixture, tmp_path):
    # 18 Oct: Docker Desktop's WSL config names credsStore "desktop.exe", whose helper the gate's trimmed PATH lacks;
    # the test uses a helper name no machine has, so it does not depend on what this machine's PATH holds
    # every image build then failed on "error getting credentials" though the code was fine
    home = tmp_path / "home"
    (home / ".docker").mkdir(parents=True)
    (home / ".docker" / "config.json").write_text('{"credsStore": "marketmind-test-absent"}', encoding="utf-8")
    result, failed, calls, gate_root = run_job(fixture, fixture["good"], "creds", HOME=str(home))
    assert failed == [], result.stdout
    assert "[PASS] docker images" in result.stdout
    assert (gate_root / "docker-config" / "config.json").read_text().strip() == "{}"
    assert (home / ".docker" / "config.json").read_text() == '{"credsStore": "marketmind-test-absent"}'   # untouched


def test_the_ai_web_page_is_a_loopback_only_client_of_the_aiad_service():
    # T-1015 (18 Oct): http://127.0.0.1:3100 refused after the move to Docker; the stack had no AI web service
    compose = (ROOT / "deploy" / "docker" / "compose.yaml").read_text(encoding="utf-8")
    block = compose.split("\n  ai-web:\n", 1)[1].split("\nnetworks:\n", 1)[0]
    assert '- "127.0.0.1:3100:3100"' in block                       # loopback only
    assert "AIAD_API_URL: http://ai:8766" in block
    assert "target: /run/aiad-session" in block and "read_only: true" in block
    assert "kite-egress" not in block and "ollama-egress" not in block
    # owner 18 Oct: the AI service accepts its internal name on the session routes only in Docker (token still required)
    # 21-22 Oct: the services took role names (aiad -> ai, aiad-web -> ai-web)
    aiad = compose.split("\n  ai:\n", 1)[1].split("\n  ai-web:\n", 1)[0]
    assert "AIAD_SESSION_SERVICE_HOST: ai\n" in aiad
    for script in ("run-docker.sh", "Run-Docker.ps1"):
        assert "aiad/apps/web" in (ROOT / "deploy" / "docker" / script).read_text(encoding="utf-8"), script

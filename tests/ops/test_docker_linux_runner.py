"""T-1527 (owner 24 Oct 2026): deploy/docker/run-docker.sh is cut to the release gate's `context` command. The rest of
the old Linux deploy runner (T-759: plan/prepare/up/rollback/down/kite-redirect, kept for the paused cloud move) had
drifted from Run-Docker.ps1 and is deleted; the deploy is scripts/mm.ps1 deploy -> Run-Docker.ps1. No Docker is used."""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

pytestmark = pytest.mark.usefixtures("git_sandbox")   # T-1628: git runs only in a sandboxed environment

ROOT = Path(__file__).resolve().parents[2]
RUNNER = ROOT / "deploy" / "docker" / "run-docker.sh"
COMPOSE = ROOT / "deploy" / "docker" / "compose.yaml"
BASH = shutil.which("bash")
needs_bash = pytest.mark.skipif(BASH is None or os.name == "nt", reason="needs bash on Linux (the gate runs in WSL)")


def test_runner_is_committed_with_unix_line_endings_and_valid_syntax():
    assert b"\r\n" not in RUNNER.read_bytes()
    if BASH and os.name != "nt":
        assert subprocess.run([BASH, "-n", str(RUNNER)], capture_output=True).returncode == 0


def test_runner_is_only_the_context_command_and_never_calls_docker_or_deletes():
    runner = RUNNER.read_text(encoding="utf-8")
    code = "\n".join(line for line in runner.splitlines() if not line.lstrip().startswith("#"))
    for gone in ("docker ", "compose", "prepare_volumes", "record_deploy", "machine_role", "kite_redirect",
                 "ensure_service_token", "ai_host_mode", "freeze_guard", "DATA_ROOT", "DEPLOY_STATE", "environments.json"):
        assert gone not in code, gone
    for forbidden in ("down -v", "--volumes", "volume rm", "image rm", "rmi", "rm -rf", "system prune"):
        assert forbidden not in runner, forbidden
    assert 'git -C "$REPO_ROOT" archive --format=tar "$sha"' in runner
    assert "rev-parse --verify HEAD" in runner


def _fixture_repo(tmp_path, extra: dict[str, str]):
    repo = tmp_path / "repo"
    files = {"mia/app.py": "print('x')\n", "aiad/src/aiad/__init__.py": "", "aiad/pyproject.toml": "[project]\n",
             # T-1772: every commit carries the AIAD dependency lock; the context fallback list names aiad/requirements
             "aiad/requirements/runtime.lock.txt": "fixture==1.0\n",
             "docs/designs/ux-register.json": "{}\n", **extra}
    for rel, text in files.items():
        (repo / rel).parent.mkdir(parents=True, exist_ok=True)
        (repo / rel).write_text(text, encoding="utf-8")
    (repo / "deploy" / "docker").mkdir(parents=True, exist_ok=True)
    shutil.copy(RUNNER, repo / "deploy" / "docker" / "run-docker.sh")
    git = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.invalid"]
    subprocess.run([*git[:3], "init", "-q"], check=True)
    subprocess.run([*git, "add", "-A"], check=True)
    subprocess.run([*git, "commit", "-q", "-m", "fixture"], check=True)
    return repo


@needs_bash
def test_context_refuses_committed_credential_or_database_paths(tmp_path):
    repo = _fixture_repo(tmp_path, {"mia/state.sqlite3": "not really a database\n"})
    base = tmp_path / "contexts"
    result = subprocess.run([BASH, str(repo / "deploy" / "docker" / "run-docker.sh"), "context"], capture_output=True,
                            text=True, timeout=60, env={**os.environ, "MARKETMIND_CONTEXT_BASE": str(base)})
    assert result.returncode != 0 and "refusing to build" in result.stderr
    assert not base.exists() or not any(base.iterdir())


@needs_bash
def test_context_unpacks_head_from_committed_source_only(tmp_path):
    repo = _fixture_repo(tmp_path, {})
    (repo / "mia" / "uncommitted.py").write_text("x = 1\n", encoding="utf-8")
    base = tmp_path / "contexts"
    result = subprocess.run([BASH, str(repo / "deploy" / "docker" / "run-docker.sh"), "context"], capture_output=True,
                            text=True, timeout=60, env={**os.environ, "MARKETMIND_CONTEXT_BASE": str(base)})
    assert result.returncode == 0, result.stderr
    ctx = Path(result.stdout.strip())
    assert ctx.parent == base and (ctx / "mia" / "app.py").is_file()
    assert not (ctx / "mia" / "uncommitted.py").exists()
    assert (ctx / "aiad" / "requirements" / "runtime.lock.txt").is_file()
    assert (ctx / ".source-sha").read_text() == ctx.name


def test_images_are_tagged_by_commit_so_the_previous_deployment_can_restart():
    services = yaml.safe_load(COMPOSE.read_text(encoding="utf-8"))["services"]
    # T-2123: the collector is its own project (compose.feed.yaml), same image naming
    services.update(yaml.safe_load(COMPOSE.with_name("compose.feed.yaml").read_text(encoding="utf-8"))["services"])
    images = {service["image"] for service in services.values()}
    # T-1201 (owner 21 Oct): one image per service, named by its role like the service and the container
    assert {name: service["image"] for name, service in services.items()} == {
        name: f"marketmind/{name}:${{MARKETMIND_IMAGE_TAG:-prod}}" for name in services}
    assert len(images) == len(services) == 8   # T-1225: ai-web retired


def test_t1750_no_comment_names_run_docker_sh_as_a_deploy_runner():
    # T-1750: after T-1527 cut it to the gate's `context` command, these files still named run-docker.sh as a writer of the
    # service token / volumes / news writer / Kite redirect, a freeze-guard caller or a stack runner
    for rel in ("deploy/docker/compose.yaml", "deploy/docker/compose.ai-always.yaml", "deploy/docker/environments.json",
                "deploy/ops.conf", "deploy/live-machines.txt", "scripts/market_hours_guard.py",
                "mia/market_observability/page_timing.py", "mia/market_observability/service_token.py",
                "docs/architecture/owners.yaml"):
        assert "run-docker.sh" not in (ROOT / rel).read_text(encoding="utf-8-sig"), rel

"""T-759 (C-01): the Linux runner prepares bind-mount directories with container ownership, tags images by commit
and can restart the previous deployment, without ever deleting volumes. No Docker daemon is used: every functional
case stops before the first docker call."""
from __future__ import annotations

import os
import re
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
needs_bash = pytest.mark.skipif(BASH is None, reason="bash is not installed")


def compose_data_dirs() -> set[str]:
    """Every host directory compose bind-mounts below MARKETMIND_DATA_ROOT (T-946: named volumes are not host folders;
    run-docker.sh prepares them separately, tests/ops/test_t946_volumes.py)."""
    services = yaml.safe_load(COMPOSE.read_text(encoding="utf-8"))["services"]
    found = set()
    for service in services.values():
        for mount in service.get("volumes", []):
            if mount["type"] == "volume":
                continue
            match = re.fullmatch(r"\$\{MARKETMIND_DATA_ROOT:\?[^}]*\}/(.+)", mount["source"])
            assert match, f"bind source outside the data root: {mount['source']}"
            found.add(match.group(1))
    return found


OFF_HOURS = "2026-10-24T12:00:00+05:30"   # T-1521: a Saturday, so the change-freeze guard never decides these cases


def run(*args, env=None, cwd=None):
    full_env = {**os.environ, "MM_NOW": OFF_HOURS, **(env or {})}
    return subprocess.run([BASH, str(RUNNER), *args], capture_output=True, text=True, env=full_env, cwd=cwd,
                          timeout=60)


def test_runner_is_committed_with_unix_line_endings_and_valid_syntax():
    assert b"\r\n" not in RUNNER.read_bytes()
    if BASH:
        assert subprocess.run([BASH, "-n", str(RUNNER)], capture_output=True).returncode == 0


@needs_bash
def test_plan_covers_exactly_the_compose_bind_mounts_with_container_owners(tmp_path):
    result = run("plan", env={"MARKETMIND_DATA_ROOT": str(tmp_path)})
    assert result.returncode == 0, result.stderr
    # relative to the data root, not the last name: the candle mounts are nested (server-candles/zerodha, /config, /tickers)
    rows = {Path(line.split()[0]).relative_to(tmp_path).as_posix(): line.split()[1:] for line in result.stdout.splitlines()}
    assert set(rows) == compose_data_dirs()
    # T-946: client-cache (the only uid-1000 folder) is a named volume now; every bind folder left is the Python services'
    assert "client-cache" not in rows
    assert all(rows[name] == ["10001:10001", "0750"] for name in rows)


@needs_bash
@pytest.mark.skipif(hasattr(os, "geteuid") and os.geteuid() == 0, reason="the refusal is for non-root callers")
def test_prepare_refuses_without_root(tmp_path):
    result = run("prepare", env={"MARKETMIND_DATA_ROOT": str(tmp_path / "data")})
    assert result.returncode != 0 and "root" in result.stderr
    assert not (tmp_path / "data").exists()


@needs_bash
def test_up_refuses_before_docker_when_data_directories_are_missing(tmp_path):
    result = run("up", env={"MARKETMIND_DATA_ROOT": str(tmp_path / "data"), "PATH": os.environ["PATH"]})
    assert result.returncode != 0
    assert "prepare" in result.stderr and "missing" in result.stderr


@needs_bash
def test_build_refuses_committed_credential_or_database_paths(tmp_path):
    repo = tmp_path / "repo"
    (repo / "deploy" / "docker").mkdir(parents=True)
    shutil.copy(RUNNER, repo / "deploy" / "docker" / "run-docker.sh")
    shutil.copy(COMPOSE, repo / "deploy" / "docker" / "compose.yaml")
    shutil.copy(RUNNER.parent / "environments.json", repo / "deploy" / "docker" / "environments.json")   # T-1575
    for rel in ("scripts/market_hours_guard.py", "scripts/mm_policy.py", "deploy/ops.conf",
                "mia/config/market_calendar.json"):   # T-1521: build is refused without the change-freeze guard
        (repo / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / rel, repo / rel)
    (repo / "mia" / "app.py").write_text("print('x')\n")
    (repo / "mia" / "state.sqlite3").write_text("not really a database\n")
    git = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.invalid"]
    subprocess.run([*git[:3], "init", "-q"], check=True)
    subprocess.run([*git, "add", "-A"], check=True)
    subprocess.run([*git, "commit", "-q", "-m", "fixture"], check=True)
    result = subprocess.run([BASH, str(repo / "deploy" / "docker" / "run-docker.sh"), "build"], capture_output=True,
                            text=True, timeout=60, env={**os.environ, "MARKETMIND_HOME": str(tmp_path / "home"),
                                                        "MM_NOW": OFF_HOURS})
    assert result.returncode != 0 and "refusing to build" in result.stderr
    assert not (tmp_path / "home" / "contexts").exists() or not any((tmp_path / "home" / "contexts").iterdir())


def test_images_are_tagged_by_commit_so_the_previous_deployment_can_restart():
    services = yaml.safe_load(COMPOSE.read_text(encoding="utf-8"))["services"]
    images = {service["image"] for service in services.values()}
    # T-1201 (owner 21 Oct): one image per service, named by its role like the service and the container
    assert {name: service["image"] for name, service in services.items()} == {
        name: f"marketmind/{name}:${{MARKETMIND_IMAGE_TAG:-prod}}" for name in services}
    assert len(images) == len(services) == 8   # T-1225: ai-web retired
    runner = RUNNER.read_text(encoding="utf-8")
    assert 'export MARKETMIND_IMAGE_TAG="${sha:0:12}"' in runner
    rollback = runner.split("    rollback)", 1)[1].split(";;", 1)[0]
    assert "--no-build" in rollback and "compose build" not in rollback


def test_runner_builds_only_committed_source_and_never_deletes_volumes_or_images():
    runner = RUNNER.read_text(encoding="utf-8")
    assert 'git -C "$REPO_ROOT" archive --format=tar "$sha"' in runner
    assert "rev-parse --verify HEAD" in runner
    for forbidden in ("down -v", "--volumes", "volume rm", "image rm", "rmi", "rm -rf", "system prune"):
        assert forbidden not in runner, forbidden


@needs_bash
@pytest.mark.parametrize("url", ["https://marketmind-vm.example-tailnet.ts.net/kite-callback",
                                 "http://127.0.0.1:4000/kite-callback", "http://localhost:4000/kite-callback"])
def test_kite_redirect_is_stored_per_host_and_exported_to_compose(tmp_path, url):
    env = {"MARKETMIND_HOME": str(tmp_path)}
    result = run("kite-redirect", url, env=env)
    assert result.returncode == 0, result.stderr
    assert (tmp_path / "deploy" / "kite-redirect-url").read_text() == url
    shown = run("kite-redirect", env=env)
    assert shown.returncode == 0 and shown.stdout.strip() == url
    runner = RUNNER.read_text(encoding="utf-8")
    assert 'export MARKETMIND_KITE_REDIRECT_URL=' in runner


@needs_bash
@pytest.mark.parametrize("url", ["http://marketmind-vm.example.ts.net/kite-callback",   # plain http off this host
                                 "https://vm.example.ts.net/callback",
                                 "https://vm.example.ts.net/kite-callback?x=1",
                                 "https://user:pw@vm.example.ts.net/kite-callback",
                                 "javascript:alert(1)//kite-callback", ""])
def test_kite_redirect_rejects_urls_kite_or_settings_would_not_accept(tmp_path, url):
    result = run("kite-redirect", url, env={"MARKETMIND_HOME": str(tmp_path)})
    assert result.returncode != 0 and "Kite redirect" in result.stderr
    assert not (tmp_path / "deploy" / "kite-redirect-url").exists()


def _machine_role(tmp_path, role="", hostname="cloud-vm", listed="# c\nLAPTOP-LIVE\n"):
    """Run run-docker.sh's machine_role() alone (no docker): a fake hostname and repo root under tmp_path."""
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir(exist_ok=True)
    (fake_bin / "hostname").write_text(f"#!/bin/sh\necho {hostname}\n")
    (fake_bin / "hostname").chmod(0o755)
    (tmp_path / "repo" / "deploy").mkdir(parents=True, exist_ok=True)
    (tmp_path / "repo" / "deploy" / "live-machines.txt").write_bytes(listed.encode())
    script = (f"eval \"$(sed -n '/^machine_role() {{/,/^}}/p' {RUNNER})\"; "
              f"DEPLOY_STATE={tmp_path / 'state'}; REPO_ROOT={tmp_path / 'repo'}; ROLE='{role}'; machine_role")
    result = subprocess.run([BASH, "-c", script], capture_output=True, text=True, timeout=30,
                            env={**os.environ, "PATH": f"{fake_bin}:{os.environ.get('PATH', '')}"})
    assert result.returncode == 0, result.stderr
    return result.stdout.strip()


@needs_bash
def test_t912_machine_role_is_saved_reused_and_falls_back_to_the_live_machine_list(tmp_path):
    """T-917 (owner 17 Oct: "Machine role not set" on the live PC): a container's hostname is its id, so the runner
    resolves the role on the host (--role, saved > saved role > hostname in deploy/live-machines.txt) for Compose."""
    assert _machine_role(tmp_path) == ""                                   # nothing set: not set (never guessed)
    assert _machine_role(tmp_path, hostname="laptop-live") == "live"       # listed (case-insensitive)
    assert _machine_role(tmp_path, hostname="laptop-live", listed="LAPTOP-LIVE\r\n") == "live"   # CRLF checkout
    assert _machine_role(tmp_path, role="dev", hostname="laptop-live") == "dev"   # --role wins and is saved
    assert (tmp_path / "state" / "machine-role").read_text() == "dev"
    assert _machine_role(tmp_path, hostname="laptop-live") == "dev"        # a later deploy without --role keeps it
    (tmp_path / "state" / "machine-role").write_text("bogus")
    assert _machine_role(tmp_path, hostname="laptop-live") == "live"       # a damaged file is ignored
    runner = RUNNER.read_text(encoding="utf-8")
    assert 'export MARKETMIND_ROLE="$(machine_role)"' in runner and 'export MARKETMIND_ROLE="${ROLE:-}"' not in runner


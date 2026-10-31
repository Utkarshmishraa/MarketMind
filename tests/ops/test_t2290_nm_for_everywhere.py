"""T-2290 (29 Oct 2026): every script takes its node_modules from nm_for (scripts/nm-cache.sh), the install that
matches the commit's package-lock, like the gate does.

Root cause: scripts/post-deploy-smoke.sh and scripts/perf-probe.sh exported NODE_PATH=/opt/marketmind/mia/web/
node_modules (a 15 Oct shared install, 9 packages behind the lock, COMMANDS.md known problem 21), and the gates,
hotfix check and targeted runners fell back to it whenever nm_for printed nothing. Now nm_for needs no candidate
folder, and no script, test or doc names the shared folder as a default.
"""
import os
import shutil
import subprocess
from pathlib import Path

import pytest
from gate_harness import NM_SCRIPTS, fake_repo, nm_cached_install

ROOT = Path(__file__).resolve().parents[2]
SHARED = "/opt/marketmind/mia/web/" + "node_modules"
NODE = next((p for p in ("/opt/node/bin/node", "/usr/local/bin/node", "/usr/bin/node") if os.path.exists(p)), None)
posix = pytest.mark.skipif(shutil.which("bash") is None or os.name == "nt", reason="needs POSIX bash")
SCANNED = ("scripts", "deploy", "tests", ".claude/skills")
SUFFIXES = {".sh", ".ps1", ".psm1", ".py", ".cjs", ".js", ".mjs", ".ts", ".json", ".yaml", ".yml", ".md", ".conf"}


def test_no_script_test_or_skill_names_the_shared_node_modules():
    hits = []
    for top in SCANNED:
        for p in (ROOT / top).rglob("*"):
            if p.suffix not in SUFFIXES or "node_modules" in p.parts or not p.is_file():
                continue
            text = p.read_text(encoding="utf-8", errors="replace")
            if SHARED in text or "client" + "mods" in text:
                hits.append(str(p.relative_to(ROOT)))
    assert hits == []


def test_commands_never_tell_an_agent_to_link_or_export_the_shared_folder():
    text = (ROOT / "docs" / "COMMANDS.md").read_text(encoding="utf-8")
    assert f"NODE_PATH={SHARED}" not in text
    assert "link `/opt/marketmind/...` node_modules" not in text


@pytest.mark.parametrize("script", ["scripts/post-deploy-smoke.sh", "scripts/perf-probe.sh"])
def test_smoke_and_probe_source_the_one_helper(script):
    text = (ROOT / script).read_text(encoding="utf-8")
    assert '. "$REPO/scripts/nm-cache.sh"' in text and 'nm_for "$REPO/core/web"' in text


@posix
def test_nm_for_without_a_candidate_gives_the_cached_install_of_the_lock(tmp_path):
    repo = fake_repo(tmp_path, real=NM_SCRIPTS)
    nm = nm_cached_install(repo, tmp_path / "cache")
    out = subprocess.run(["bash", "-c", '. "$0/scripts/nm-cache.sh"; nm_for "$0/core/web"', str(repo)],
                         env={**os.environ, "NM_CACHE_ROOT": str(tmp_path / "cache")},
                         capture_output=True, text=True, check=True)
    assert out.stdout.strip() == str(nm) and out.stderr == ""


@posix
@pytest.mark.skipif(NODE is None, reason="needs node (WSL)")
def test_the_smoke_runs_playwright_from_the_install_nm_for_gives(tmp_path):
    fake = ("const fs = require('fs'), path = require('path'); const a = process.argv;\n"
            "fs.writeFileSync(path.join(a[a.indexOf('--out') + 1], 'node_path.txt'), process.env.NODE_PATH || '');\n")
    repo = fake_repo(tmp_path, real=("scripts/post-deploy-smoke.sh", "deploy/docker/environments.json", *NM_SCRIPTS),
                     stubs={"scripts/post-deploy-smoke.cjs": fake})
    nm = nm_cached_install(repo, tmp_path / "cache")
    r = subprocess.run(["bash", str(repo / "scripts" / "post-deploy-smoke.sh"), "0" * 40, "http://127.0.0.1:9"],
                       env={**os.environ, "NM_CACHE_ROOT": str(tmp_path / "cache")}, capture_output=True, text=True,
                       timeout=60)
    assert r.returncode == 0, r.stdout + r.stderr
    (attempt,) = [p for p in (repo / "local-data" / "deploy-smoke").iterdir() if p.is_dir()]
    assert (attempt / "node_path.txt").read_text(encoding="utf-8") == str(nm)

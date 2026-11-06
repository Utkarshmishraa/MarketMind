"""T-659 (10 Oct 2026): the gate/precheck test a commit's OWN dependencies when its package-lock differs from the
deployed one (T-648 added @axe-core/playwright; the linked deployed node_modules lacked it, so every client e2e spec
aborted). nm_for (scripts/nm-cache.sh) returns the deployed folder when its INSTALLED packages match the lock (T-2135,
scripts/nm-check.cjs: xlsx 0.18.5 installed, 0.20.3 locked), else a cached `npm ci`."""
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
HELPER = ROOT / "scripts" / "nm-cache.sh"
CHECK = ROOT / "scripts" / "nm-check.cjs"
NODE = shutil.which("node") or ("/opt/node/bin/node" if Path("/opt/node/bin/node").exists() else None)
pytestmark = pytest.mark.skipif(shutil.which("bash") is None or os.name == "nt", reason="needs POSIX bash")
needs_node = pytest.mark.skipif(NODE is None, reason="needs node")


def lock(**pkgs):
    return json.dumps({"lockfileVersion": 3, "packages": {"": {"name": "client"},
                       **{f"node_modules/{n}": v if isinstance(v, dict) else {"version": v} for n, v in pkgs.items()}}})


def install(nm, name, version):
    (nm / name).mkdir(parents=True, exist_ok=True)
    (nm / name / "package.json").write_text(json.dumps({"name": name, "version": version}))


def setup(tmp_path, app_lock, deployed_xlsx="0.20.3"):
    deploy = tmp_path / "deploy" / "client"; (deploy / "node_modules" / ".bin").mkdir(parents=True)
    (deploy / "package-lock.json").write_text(app_lock)            # T-2135: an identical lock beside stale modules
    install(deploy / "node_modules", "xlsx", deployed_xlsx)
    app = tmp_path / "work" / "client"; app.mkdir(parents=True)
    (app / "package.json").write_text("{}")
    (app / "package-lock.json").write_text(app_lock)
    stub = tmp_path / "bin"; stub.mkdir()
    (stub / "npm").write_text("#!/bin/sh\nmkdir -p node_modules/.bin && touch node_modules/.bin/vitest && chmod +x node_modules/.bin/vitest\necho ci >> \"$NPM_CALLS\"\n")
    (stub / "npm").chmod(0o755)
    path = f"{stub}:{Path(NODE).parent}:{os.environ['PATH']}" if NODE else f"{stub}:{os.environ['PATH']}"
    env = {**os.environ, "PATH": path, "NM_CACHE_ROOT": str(tmp_path / "cache"), "NPM_CALLS": str(tmp_path / "calls")}
    return app, deploy / "node_modules", env


def nm_for(app, deployed, env):
    out = subprocess.run(["bash", "-c", f'. "{HELPER}"; nm_for "$0" "$1"', str(app), str(deployed)],
                         env=env, capture_output=True, text=True, check=True)
    return out.stdout.strip()


@needs_node
def test_matching_installed_modules_use_the_deployed_folder(tmp_path):
    app, deployed, env = setup(tmp_path, lock(xlsx="0.20.3"))
    assert nm_for(app, deployed, env) == str(deployed)
    assert not (tmp_path / "calls").exists()


@needs_node
def test_stale_installed_version_gets_a_clean_install_although_the_locks_are_identical(tmp_path):
    app, deployed, env = setup(tmp_path, lock(xlsx="0.20.3"), deployed_xlsx="0.18.5")
    assert nm_for(app, deployed, env).startswith(str(tmp_path / "cache"))
    assert (tmp_path / "calls").read_text().count("ci") == 1


@needs_node
def test_changed_lock_gets_a_cached_clean_install_once(tmp_path):
    app, deployed, env = setup(tmp_path, lock(xlsx="0.20.3", **{"@axe-core/playwright": "4.13.0"}))
    first = nm_for(app, deployed, env)
    assert first.startswith(str(tmp_path / "cache")) and first.endswith("/node_modules")
    assert Path(first, ".bin", "vitest").exists()
    assert nm_for(app, deployed, env) == first                       # cached: npm ran once
    assert (tmp_path / "calls").read_text().count("ci") == 1
    assert sorted(p.name for p in deployed.iterdir()) == [".bin", "xlsx"]   # deploy untouched


def check(tmp_path, lock_text, nm):
    (tmp_path / "package-lock.json").write_text(lock_text)
    return subprocess.run([NODE, str(CHECK), str(tmp_path / "package-lock.json"), str(nm)], capture_output=True, text=True)


@needs_node
def test_nm_check_fails_clearly_on_a_version_that_differs_from_the_lock(tmp_path):
    nm = tmp_path / "node_modules"; install(nm, "xlsx", "0.18.5"); install(nm, "react", "19.0.0")
    r = check(tmp_path, lock(xlsx="0.20.3", react="19.0.0"), nm)
    assert r.returncode == 1
    assert "[FAIL]" in r.stderr and "xlsx installed 0.18.5, lock 0.20.3" in r.stderr and "react" not in r.stderr


@needs_node
def test_nm_check_passes_matching_nested_and_skips_absent_optional(tmp_path):
    nm = tmp_path / "node_modules"; install(nm, "xlsx", "0.20.3"); install(nm / "a" / "node_modules", "b", "2.0.0")
    install(nm, "a", "1.0.0")
    r = check(tmp_path, lock(xlsx="0.20.3", a="1.0.0", **{"a/node_modules/b": "2.0.0",
                                                          "fsevents": {"version": "2.3.3", "optional": True}}), nm)
    assert r.returncode == 0, r.stderr
    r = check(tmp_path, lock(xlsx="0.20.3", missing="1.0.0"), nm)
    assert r.returncode == 1 and "missing installed MISSING, lock 1.0.0" in r.stderr


@needs_node
def test_nm_check_refuses_a_lock_without_packages(tmp_path):
    assert check(tmp_path, '{"lockfileVersion": 1}', tmp_path).returncode == 2


def test_gate_and_precheck_use_the_helper():
    assert "nm_for" in (ROOT / "scripts" / "release-gate.sh").read_text(encoding="utf-8")
    # T-1531: precheck runs the gate's own client suites, so it uses the gate's helper call
    assert 'release-gate.sh" --area "$WHAT"' in (ROOT / "scripts" / "precheck.sh").read_text(encoding="utf-8")


@needs_node
def test_t3026_two_work_copies_of_one_lock_share_one_install(tmp_path):
    """T-3026 (owner 6 Nov 2026): keyed by '<work folder>-<hash>', each agent copy (vt2873, t3010-web...) installed the
    same lock again: 105 folders, 53 GB. Now one folder per lock hash."""
    app, deployed, env = setup(tmp_path, lock(xlsx="0.20.3", **{"@axe-core/playwright": "4.13.0"}))
    other = tmp_path / "agent-copy" / "web"; other.mkdir(parents=True)
    for name in ("package.json", "package-lock.json"):
        (other / name).write_text((app / name).read_text())
    assert nm_for(app, deployed, env) == nm_for(other, deployed, env)
    assert (tmp_path / "calls").read_text().count("ci") == 1
    assert len([p for p in (tmp_path / "cache").iterdir() if not p.name.startswith(".")]) == 1


@needs_node
def test_t3026_old_cache_folders_are_pruned_to_the_newest_three(tmp_path):
    app, deployed, env = setup(tmp_path, lock(xlsx="0.20.3", **{"@axe-core/playwright": "4.13.0"}))
    cache = tmp_path / "cache"; cache.mkdir()
    for i in range(6):                                # old-style names from earlier work copies, oldest first
        old = cache / f"vt{i}-aec76acb3091be0e"; (old / "node_modules").mkdir(parents=True)
        os.utime(old, (1_700_000_000 + i, 1_700_000_000 + i))
    used = nm_for(app, deployed, env)
    left = sorted(p.name for p in cache.iterdir() if not p.name.startswith("."))
    assert Path(used).parent.name in left and len(left) == 3
    assert "vt0-aec76acb3091be0e" not in left and "vt5-aec76acb3091be0e" in left

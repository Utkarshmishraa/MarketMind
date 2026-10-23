"""T-659 (10 Oct 2026): the gate/precheck test a commit's OWN dependencies when its package-lock differs from the
deployed one (T-648 added @axe-core/playwright; the linked deployed node_modules lacked it, so every client e2e spec
aborted). nm_for (scripts/nm-cache.sh) returns the deployed folder for an unchanged lock, else a cached `npm ci`."""
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
HELPER = ROOT / "scripts" / "nm-cache.sh"
pytestmark = pytest.mark.skipif(shutil.which("bash") is None or os.name == "nt", reason="needs POSIX bash")


def setup(tmp_path, same_lock):
    deploy = tmp_path / "deploy" / "client"; (deploy / "node_modules" / ".bin").mkdir(parents=True)
    (deploy / "package-lock.json").write_text('{"lock": 1}')
    app = tmp_path / "work" / "client"; app.mkdir(parents=True)
    (app / "package.json").write_text("{}")
    (app / "package-lock.json").write_text('{"lock": 1}' if same_lock else '{"lock": 2, "axe": true}')
    stub = tmp_path / "bin"; stub.mkdir()
    (stub / "npm").write_text("#!/bin/sh\nmkdir -p node_modules/.bin && touch node_modules/.bin/vitest && chmod +x node_modules/.bin/vitest\necho ci >> \"$NPM_CALLS\"\n")
    (stub / "npm").chmod(0o755)
    env = {**os.environ, "PATH": f"{stub}:{os.environ['PATH']}", "NM_CACHE_ROOT": str(tmp_path / "cache"),
           "NPM_CALLS": str(tmp_path / "calls")}
    return app, deploy / "node_modules", env


def nm_for(app, deployed, env):
    out = subprocess.run(["bash", "-c", f'. "{HELPER}"; nm_for "$0" "$1"', str(app), str(deployed)],
                         env=env, capture_output=True, text=True, check=True)
    return out.stdout.strip()


def test_unchanged_lock_uses_the_deployed_modules(tmp_path):
    app, deployed, env = setup(tmp_path, same_lock=True)
    assert nm_for(app, deployed, env) == str(deployed)
    assert not (tmp_path / "calls").exists()


def test_changed_lock_gets_a_cached_clean_install_once(tmp_path):
    app, deployed, env = setup(tmp_path, same_lock=False)
    first = nm_for(app, deployed, env)
    assert first.startswith(str(tmp_path / "cache")) and first.endswith("/node_modules")
    assert Path(first, ".bin", "vitest").exists()
    assert nm_for(app, deployed, env) == first                       # cached: npm ran once
    assert (tmp_path / "calls").read_text().count("ci") == 1
    assert not any(deployed.iterdir()) or list(deployed.iterdir()) == [deployed / ".bin"]   # deploy untouched


def test_gate_and_precheck_use_the_helper():
    assert "nm_for" in (ROOT / "scripts" / "release-gate.sh").read_text(encoding="utf-8")
    # T-1531: precheck runs the gate's own client suites, so it uses the gate's helper call
    assert 'release-gate.sh" --area "$WHAT"' in (ROOT / "scripts" / "precheck.sh").read_text(encoding="utf-8")

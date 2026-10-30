"""T-1459 (22 Oct 18:39): the first deploy of the connection fix rolled itself back and nobody could say why.

Root cause of the lost evidence: scripts/post-deploy-smoke.sh wrote every smoke of a SHA into
local-data/deploy-smoke/<sha>/, so the next smoke of the same SHA (a retry, or the rollback's smoke of the last good
SHA) overwrote result.json and the screenshots of the failed attempt. Now every attempt gets its own
<UTC stamp>-<sha8> folder that is never reused, and mm.ps1 appends one deploy-log.tsv row per attempt.
The script runs for real here with a stand-in for the Playwright part (post-deploy-smoke.cjs).
"""
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest
from gate_harness import NM_SCRIPTS, nm_cached_install

ROOT = Path(__file__).resolve().parents[2]
SMOKE_SH = ROOT / "scripts" / "post-deploy-smoke.sh"
MM = ROOT / "scripts" / "mm.ps1"
ENV_FILE = ROOT / "deploy" / "docker" / "environments.json"   # T-1575: the one list of environments
ENVS = json.loads(ENV_FILE.read_text(encoding="utf-8"))["environments"]
NODE = next((p for p in ("/opt/node/bin/node", "/usr/local/bin/node", "/usr/bin/node") if os.path.exists(p)), None)
FAKE_CJS = """const fs = require('fs'), path = require('path');
const a = process.argv, out = a[a.indexOf('--out') + 1];
fs.writeFileSync(path.join(out, 'result.json'), JSON.stringify({argv: a.slice(2), exit: Number(process.env.FAKE_SMOKE_EXIT || 0)}));
process.exit(Number(process.env.FAKE_SMOKE_EXIT || 0));
"""
FOLDER = re.compile(r"^\d{8}T\d{6}Z-[0-9a-f]{8}(-\d+)?$")

pytestmark = pytest.mark.skipif(shutil.which("bash") is None or NODE is None, reason="needs bash and node (WSL)")


@pytest.fixture()
def repo(tmp_path):
    (tmp_path / "scripts").mkdir()
    shutil.copy(SMOKE_SH, tmp_path / "scripts" / "post-deploy-smoke.sh")
    (tmp_path / "deploy" / "docker").mkdir(parents=True)
    shutil.copy(ENV_FILE, tmp_path / "deploy" / "docker" / "environments.json")
    (tmp_path / "scripts" / "post-deploy-smoke.cjs").write_text(FAKE_CJS, encoding="utf-8")
    for rel in NM_SCRIPTS:                    # T-2290: the smoke takes its node_modules from nm_for
        shutil.copy(ROOT / rel, tmp_path / rel)
    nm_cached_install(tmp_path, tmp_path / "nmcache")
    return tmp_path


def smoke(repo, sha, exit_code, base=ENVS["prod"]["url"]):
    env = dict(os.environ, FAKE_SMOKE_EXIT=str(exit_code), NM_CACHE_ROOT=str(repo / "nmcache"))
    return subprocess.run(["bash", str(repo / "scripts" / "post-deploy-smoke.sh"), sha, base, sha], env=env,
                          capture_output=True, text=True, timeout=60).returncode


def attempts(repo):
    root = repo / "local-data" / "deploy-smoke"
    return sorted(p for p in root.iterdir() if p.is_dir())


def attempt_info(folder):
    return dict(line.split("\t", 1) for line in (folder / "attempt.txt").read_text(encoding="utf-8").splitlines())


def test_a_second_smoke_of_the_same_sha_keeps_the_first_attempt(repo):
    sha = "0123456789abcdef0123456789abcdef01234567"
    assert smoke(repo, sha, 1) == 1        # the failed attempt
    assert smoke(repo, sha, 0) == 0        # its retry (or a rollback's smoke) right after, often in the same second
    first, second = attempts(repo)
    assert FOLDER.match(first.name) and FOLDER.match(second.name), (first.name, second.name)
    assert first.name.split("-")[1] == second.name.split("-")[1] == sha[:8]
    assert json.loads((first / "result.json").read_text())["exit"] == 1     # not overwritten
    assert attempt_info(first)["exit"] == "1" and attempt_info(second)["exit"] == "0"
    assert attempt_info(first)["sha"] == sha and attempt_info(first)["base"] == ENVS["prod"]["url"]
    latest = (repo / "local-data" / "deploy-smoke" / "latest.txt").read_text().strip()
    assert latest == str(second)


def test_the_on_demand_browser_smoke_no_longer_writes_the_rollback_history(repo):
    # T-2123: the post-deploy check is the one writer (tests/ops/test_t2123_release_in_minutes.py)
    hist = repo / "local-data" / "deploy-smoke" / "good-history.txt"
    hist.parent.mkdir(parents=True)
    hist.write_text("aaaa1111\n", encoding="utf-8")
    assert smoke(repo, "bbbb2222", 0) == 0
    assert hist.read_text().split() == ["aaaa1111"]


def test_mm_logs_every_attempt_and_points_at_the_attempt_folder():
    mm = MM.read_text(encoding="utf-8-sig")
    body = mm[mm.index("function DeployWithSmoke"):mm.index("switch ($Command)")]
    assert "deploy-smoke\\$sha" not in mm                                    # the old shared per-SHA folder
    for outcome in ("NOT DEPLOYED (Run-Docker exit", "DEPLOYED, smoke passed", "SMOKE FAILED (smoke exit", "ROLLBACK after $sha"):
        # T-2442: the rollback rows are per commit group of the desired-stack record ($g.Sha8 / $svcArg)
        assert any(f'Record {who} "{outcome}' in body for who in ("$sha $service", "$prev $service", "$g.Sha8 $svcArg")), outcome
    # T-1488: the row is written by the one record writer, DeployEvidence.ps1 (Run-Docker's direct deploys use it too)
    record = (ROOT / "deploy" / "docker" / "DeployEvidence.ps1").read_text(encoding="utf-8-sig")
    assert "Add-MmDeployRecord -LocalData $localData" in mm and "latest.txt" in mm
    assert "'deploy-log.tsv'" in record and "Add-Content" in record
    assert "$script:RunDockerExit = $LASTEXITCODE" in mm[mm.index("function Deploy("):mm.index("function AiHostMode")]

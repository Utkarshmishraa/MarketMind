"""T-1275: the release gate runs the post-deploy smoke's write-probe tests (scripts/smoke-write-probe.test.cjs; fake
fetch, no live stack) and checks the smoke actually calls the probe and fails on it."""
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_write_probe_node_tests_pass():
    result = subprocess.run(["node", "--test", "scripts/smoke-write-probe.test.cjs"], cwd=ROOT, text=True,
                            capture_output=True, check=False)
    assert result.returncode == 0, result.stdout + result.stderr


def test_the_smoke_runs_the_probe_and_counts_it_as_a_check():
    smoke = (ROOT / "scripts" / "post-deploy-smoke.cjs").read_text(encoding="utf-8")
    assert "require('./smoke-write-probe.cjs')" in smoke
    assert "await writeProbe(BASE)" in smoke and "fails: probe.ok ? [] : [probe.reason]" in smoke

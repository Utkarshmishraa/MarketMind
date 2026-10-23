"""T-1515: the post-deploy smoke's page timing (scripts/page-timing.cjs) runs its node tests (fake page and clock, no
live stack). Root cause of the "15.1 s /orchestrator, 15.2 s /chart" smoke figures: Playwright's networkidle never
fires while a page holds its event stream open, so the smoke always waited out its 15 s cap there."""
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_page_timing_node_tests_pass():
    result = subprocess.run(["node", "--test", "scripts/page-timing.test.cjs"], cwd=ROOT, text=True,
                            capture_output=True, check=False)
    assert result.returncode == 0, result.stdout + result.stderr


def test_the_smoke_settles_without_waiting_for_event_streams():
    smoke = (ROOT / "scripts" / "post-deploy-smoke.cjs").read_text(encoding="utf-8")
    assert "require('./page-timing.cjs')" in smoke and "networkidle" not in smoke

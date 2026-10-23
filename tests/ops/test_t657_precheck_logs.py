"""T-657 (10 Oct 2026): precheck logs go to a per-run folder that survives the run.

Fixed names (/tmp/precheck-build.log, /tmp/precheck-aiad-build.log) left root-owned by one run made every later
non-root precheck report both builds as FAILED (permission denied) without building; the client e2e logs lived in the
work copy that the EXIT trap deletes, so a failing e2e could not be read afterwards. T-1531: precheck runs the release
gate's suites, so the gate's per-suite logs (client-e2e-logs included) are copied into that folder before the gate's
work dir is freed."""
import re
from pathlib import Path

PRECHECK = Path(__file__).resolve().parents[2] / "scripts" / "precheck.sh"


def test_no_fixed_tmp_log_paths():
    text = PRECHECK.read_text(encoding="utf-8")
    assert not re.search(r"/tmp/precheck-[\w-]+\.log", text)
    assert 'LOGS="$(mktemp -d /tmp/precheck-logs.' in text


def test_gate_logs_are_copied_out_before_the_work_dir_is_freed():
    text = PRECHECK.read_text(encoding="utf-8")
    assert 'GATE_KEEP=1 GATE_ROOT_FILE="$LOGS/gate-root"' in text
    body = text.split("free_gate() {", 1)[1].split("\n}", 1)[0]
    assert body.index('cp -r "$groot/logs/." "$LOGS/"') < body.index('rm -rf "$groot"')
    assert "trap free_gate EXIT" in text

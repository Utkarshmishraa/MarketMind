"""T-657 (10 Oct 2026): precheck logs go to a per-run folder that survives the run.

Fixed names (/tmp/precheck-build.log, /tmp/precheck-aiad-build.log) left root-owned by one run made every later
non-root precheck report both builds as FAILED (permission denied) without building; the client e2e logs lived in the
work copy that the EXIT trap deletes, so a failing e2e could not be read afterwards."""
import re
from pathlib import Path

PRECHECK = Path(__file__).resolve().parents[2] / "scripts" / "precheck.sh"


def test_no_fixed_tmp_log_paths():
    text = PRECHECK.read_text(encoding="utf-8")
    assert not re.search(r"/tmp/precheck-[\w-]+\.log", text)
    assert 'LOGS="$(mktemp -d /tmp/precheck-logs.' in text


def test_e2e_logs_outside_the_deleted_work_copy():
    text = PRECHECK.read_text(encoding="utf-8")
    assert 'CLIENT_E2E_LOGDIR="$LOGS/' in text
    assert "trap 'rm -rf \"$W\"' EXIT" in text and "$LOGS" not in text.split("trap", 1)[1].split("\n", 1)[0]

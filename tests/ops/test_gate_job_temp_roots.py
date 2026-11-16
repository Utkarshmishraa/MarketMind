"""17 Nov 2026 (gate 43d8c27b: a test's tmp_path vanished while it ran): every change-impact gate job runs with its own
temp root, so one pytest process's temp clean-up can never remove another job's folders."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_every_gate_job_has_its_own_temp_root():
    text = (ROOT / "scripts" / "impact-gate.sh").read_text(encoding="utf-8")
    queue = text[text.index("queue() {"):text.index("# ---- end of the job queue")]
    assert 'mkdir -p "$WT/$id"' in queue and 'TMPDIR="$WT/$id"' in queue
    assert 'TMPDIR="$WT" PYTHONDONTWRITEBYTECODE' not in queue

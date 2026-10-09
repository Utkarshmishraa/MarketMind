"""R-095 follow-ups: daily disk-guard history timer (installed + listed), ideas credential retry, watchdog holiday check."""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def text(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


def test_disk_guard_timer_pair_is_daily_1930_ist_persistent_and_installed():
    timer, svc = text("deploy/systemd/marketmind-disk-guard.timer"), text("deploy/systemd/marketmind-disk-guard.service")
    assert re.search(r"^OnCalendar=\*-\*-\* 19:30 Asia/Kolkata\s*$", timer, re.M)
    assert re.search(r"^Persistent=true\s*$", timer, re.M)
    assert "disk_guard.py record" in svc and "@SUITE_DIR@" in svc and "SuccessExitStatus=1 2" in svc
    # root: the history file lives in /var/lib/marketmind. T-517 made it explicit (User=root); no User= line is also root.
    assert [l for l in svc.splitlines() if l.startswith("User=")] in ([], ["User=root"])
    suite = text("scripts/install-suite.sh")
    assert "marketmind-disk-guard.service" in suite and "marketmind-disk-guard.timer" in suite
    assert "marketmind-disk-guard.timer" in text("scripts/post-update.sh")


def test_disk_guard_record_is_idempotent_per_day(tmp_path):
    import sys
    sys.path.insert(0, str(ROOT / "scripts"))
    import disk_guard
    path = tmp_path / "h.json"
    report = {"day": "2026-10-06", "free_gb": 50.0, "stores": {"A": {"bytes": 10}}}
    assert disk_guard.record(report, path) == "recorded"
    assert disk_guard.record(report, path) == "recorded"
    assert len(disk_guard.load_history(path)) == 1


def test_ideas_credential_retry_is_60_seconds_and_configurable():
    src = text("mia/orchestrator/ideas/service.py")
    assert re.search(r'CREDENTIAL_RETRY_S = float\(.*IDEAS_CREDENTIAL_RETRY_SECONDS.*or 60\)', src)
    # T-261 (8 Oct): the wait goes through a heartbeat-aware helper (beats every 30 s while it waits)
    assert re.search(r"await (asyncio\.sleep|wait)\(CREDENTIAL_RETRY_S\)", src) and "asyncio.sleep(300)" not in src


def test_collector_idle_retry_is_wired_from_the_engine():
    src = text("mia/signal_engine/service.py")
    assert "idle_retry_s" in src and "retry_window" in src and "_maybe_rewarm" in src

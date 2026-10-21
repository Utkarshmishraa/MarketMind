"""AI resource guard (specialist decision 8 Oct 2026, docs/reviews/2026-10/ai-resource-panel-2026-10-08.md).

Morning Check prints an advisory power reminder that never affects the verdict. The WSL installer's systemd drop-ins,
model pulls and Ollama upgrade (scripts/install-suite.sh, scripts/ollama-upgrade.sh) were retired with the WSL tier
(21 Oct 2026, T-1162/T-1178); under Docker the AI services are bounded by compose limits (deploy/docker/compose.yaml).
"""
from __future__ import annotations

import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import go_no_go  # noqa: E402


def test_morning_check_shows_the_power_reminder_without_changing_the_verdict():
    now = datetime(2026, 10, 9, 3, 0, tzinfo=timezone.utc)
    results = [go_no_go.Result("Disk space", go_no_go.PASS, "ok")]
    text = go_no_go.render(results, "GO", "live", {}, "abcdef12", False, now)
    assert "Reminder: Windows on AC power and 'Best performance' power mode during market hours" in text
    assert "0 blocking, 0 warning(s)." in text

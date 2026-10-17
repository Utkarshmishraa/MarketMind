"""T-261 (ADR-2, P0-3): long-running MIA units restart on any exit with a bounded back-off, and the watchdog decides
on /health/ready for the Orchestrator and the Tracker (8 Oct live measurement FAIL follow-up)."""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
UNITS = ROOT / "mia/deploy/systemd"

LONG_RUNNING = ("mia-orchestrator", "mia-tracker", "mia-athena", "mia-client", "mia-collector", "mia-insight-data")
# T-899 (17 Oct 2026): mia-insight (:4173 Project insight copy) retired, its unit template removed
RETIRED = ("mia-insight-reference", "mia-insight-compare")   # T-594 (D-34)


def _unit(name: str) -> str:
    return (UNITS / f"{name}.service.in").read_text(encoding="utf-8")


def test_long_running_units_restart_always_with_bounded_back_off():
    for name in LONG_RUNNING:
        unit = _unit(name)
        restarts = re.findall(r"^Restart=(\S+)$", unit, flags=re.M)
        assert restarts == ["always"], (name, restarts)
        assert re.search(r"^RestartSec=\d+$", unit, flags=re.M), name
        assert re.search(r"^StartLimitBurst=\d+$", unit, flags=re.M), name
        assert re.search(r"^StartLimitIntervalSec=\d+$", unit, flags=re.M), name


def test_retired_insight_units_are_gone_and_not_probed():
    for name in RETIRED:
        assert not (UNITS / f"{name}.service.in").exists(), name
    script = (ROOT / "scripts/watchdog.sh").read_text(encoding="utf-8")
    assert "4174" not in script and not any(name in script for name in RETIRED)


def test_recorder_keeps_on_failure_because_it_stops_cleanly_at_15_35():
    assert re.findall(r"^Restart=(\S+)$", _unit("mia-recorder"), flags=re.M) == ["on-failure"]


def test_watchdog_reads_ready_for_orchestrator_and_tracker():
    script = (ROOT / "scripts/watchdog.sh").read_text(encoding="utf-8")
    assert '"mia-orchestrator|http://127.0.0.1:8001/health||http://127.0.0.1:8001/health/ready"' in script
    assert '"mia-tracker|http://127.0.0.1:8002/api/tracker/status||http://127.0.0.1:8002/health/ready"' in script
    assert 'FAIL_LIMIT="$(conf_get READY_FAIL_LIMIT' in script
    conf = (ROOT / "deploy/ops.conf").read_text(encoding="utf-8")
    assert re.search(r"^READY_FAIL_LIMIT=\d+$", conf, flags=re.M)

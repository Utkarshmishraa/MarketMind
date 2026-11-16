"""T-3202 (owner 7 Nov 2026: "PC at 80-90 % memory and heating ... add a check before heavy runs, a warning on the
System page, keep 6 GB free").

1. deploy/ops.conf WINDOWS_FREE_FLOOR_MB (registered, OWNER_CHOICE: an operations bound): the free-memory floor.
2. The watchdog writes Windows free memory into heavy-work.json and a machine memory verdict (Windows RAM above
   JOBS_HEAVY_WINDOWS_RAM_MAX_PCT, Windows free below the floor, the VM below VM_FREE_HOLD_MB) into status.json.
3. scripts/heavy-run.sh heavy_work_why holds a test run below the floor (heavy_run_acquire then waits and refuses with
   one line, exit 75); a stale file never holds.
Old code: no floor key, no windows_free_mb / machine in heavy-work.json, no machine_memory in status.json, and a test
run started with 2 GB free on Windows. Fixed inputs; no Docker, WSL or Windows call."""
from __future__ import annotations

import json
import subprocess
import time

import yaml

from test_memory_budget import HEAVY, ROOT, WD, _conf, _lock_env, _why
from gate_harness import BASH

CONF = {"JOBS_HEAVY_WINDOWS_RAM_MAX_PCT": "85", "WINDOWS_FREE_FLOOR_MB": "6144", "VM_FREE_HOLD_MB": "2048"}
VM_OK = {"level": "ok", "free_mb": 9000}


def test_the_floor_is_in_config_and_registered_uncalibrated():
    registry = yaml.safe_load((ROOT / "core" / "config" / "settings_registry.yaml").read_text(encoding="utf-8"))
    rows = {r.get("source", {}).get("key"): r for r in registry["settings"] if isinstance(r, dict)}
    assert _conf("WINDOWS_FREE_FLOOR_MB") == "6144", "owner 7 Nov: keep 6 GB free"
    assert rows["WINDOWS_FREE_FLOOR_MB"]["status"] == "OWNER_CHOICE"   # T-1023: an operations bound
    assert _conf("JOBS_HEAVY_WINDOWS_RAM_MAX_PCT") == "85"


def test_machine_memory_is_high_above_the_ram_ceiling_below_the_floor_or_a_short_vm():
    total = 32 * 1024
    ok = WD.machine_memory(12 * 1024, total, VM_OK, CONF)
    assert ok["level"] == "ok" and ok["windows_free_mb"] == 12288 and "Windows 12.0 GB free" in ok["line"]
    hot = WD.machine_memory(3 * 1024, total, VM_OK, CONF)   # 90.6 % used, 3 GB free
    assert hot["level"] == "high" and "above 85%" in hot["line"] and "keep 6 GB" in hot["line"]
    assert hot["line"].startswith("Memory high: ")
    vm = WD.machine_memory(12 * 1024, total, {"level": "ok", "free_mb": 1500}, CONF)
    assert vm["level"] == "high" and "WSL VM has 1500 MB free" in vm["line"]
    assert WD.machine_memory(None, None, {"level": "unknown"}, CONF)["level"] == "unknown"


def test_the_watchdog_writes_windows_free_memory_and_status_carries_the_row(tmp_path):
    body = WD.heavy_work_step(None, CONF, 1_000_000.0, dry_run=False, state_dir=tmp_path,
                              windows_fn=lambda: (2048.0, 32768.0))
    written = json.loads((tmp_path / WD.HEAVY_WORK_FILE).read_text(encoding="utf-8"))
    assert written["windows_free_mb"] == 2048 and written["machine"]["level"] == "high"
    assert body["machine"] == written["machine"]
    unknown = WD.heavy_work_step(None, CONF, 1_000_000.0, dry_run=True, state_dir=tmp_path)
    assert unknown["windows_free_mb"] is None and unknown["machine"]["level"] == "unknown"
    report = {"at": "20261115T100000Z", "actions": [], "disk": {"level": "ok"}, "heavy_work": body}
    status = WD.status_body(report, interval_seconds=120)
    assert status["machine_memory"]["level"] == "high"


def _windows_env(tmp_path, free_mb: int, age_s: int = 0, **extra) -> dict:
    env = _lock_env(tmp_path, busy=False, **extra)
    conf = tmp_path / "ops.conf"
    conf.write_text(conf.read_text(encoding="utf-8") + "WINDOWS_FREE_FLOOR_MB=6144\n", encoding="utf-8")
    (tmp_path / "heavy-work.json").write_text(json.dumps(
        {"at": "x", "at_epoch": int(time.time()) - age_s, "backtest": False, "why": "", "vm": {"level": "ok"},
         "windows_free_mb": free_mb}), encoding="utf-8")
    return env


def test_a_test_run_waits_below_the_windows_floor_and_a_stale_file_never_holds(tmp_path):
    low = _why(_windows_env(tmp_path, 2000))
    assert low.returncode == 0 and "Windows has 2000 MB free, below WINDOWS_FREE_FLOOR_MB 6144 MB" in low.stdout
    assert _why(_windows_env(tmp_path, 9000)).returncode == 1
    assert _why(_windows_env(tmp_path, 2000, age_s=16 * 60)).returncode == 1, "a stopped watchdog never holds"
    script = f'source "{HEAVY}"; heavy_run_acquire 1 "unit test"; echo "rc=$?"'
    r = subprocess.run([BASH, "-c", script], env=_windows_env(tmp_path, 2000, MM_HEAVY_NO_WAIT="1"),
                       capture_output=True, text=True, timeout=30)
    assert "rc=75" in r.stdout and "[heavy-run] REFUSED unit test: Windows has 2000 MB free" in r.stderr

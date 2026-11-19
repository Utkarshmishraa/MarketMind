"""T-3202 (owner 7 Nov 2026: the PC at 80-90 % memory and heating; "a warning on the System page"): the readiness items
carry a Machine memory row from the host watchdog's status.json machine_memory (Windows RAM and the WSL VM), passed
through watchdog_source. High is a watch row (never "to fix", never a gate); unread is information, never "fine".
Old code: no machine item and watchdog_source dropped machine_memory. SIMULATED inputs, a fixed clock."""
from __future__ import annotations

import json
from datetime import datetime, timezone

from ideas import header_facts as hf
from ideas.system_status import watchdog_source
from ideas.tests.test_t2509_header_facts import GOOD, build

HIGH = {"level": "high", "line": "Memory high: Windows uses 91% of its RAM (above 85%). New test runs wait."}


def _with_watchdog(watchdog):
    return {**GOOD, "sources": {**GOOD["sources"], "watchdog": watchdog}}


def _machine(**kw):
    return next(i for i in build(**kw)["readiness"]["items"] if i["id"] == "machine")


def test_high_machine_memory_is_a_watch_row_and_ready_stays():
    out = build(status=_with_watchdog({"status": "OK", "machine_memory": HIGH}))
    row = next(i for i in out["readiness"]["items"] if i["id"] == "machine")
    assert row["level"] == "watch" and row["words"] == HIGH["line"] + " Pages and services can answer slower while it stays high." and row["glance"] == "Memory high"
    assert row["title"] == "Machine memory" and row["fix_href"] == "/system"
    assert out["readiness"]["state"] == "READY" and out["readiness"]["watch_count"] >= 1


def test_fine_and_unread_memory_are_information():
    fine = _machine(status=_with_watchdog({"machine_memory": {"level": "ok", "line": "Machine memory fine: x."}}))
    assert fine["level"] == "info" and fine["glance"] == "Fine"
    unread = _machine(status=_with_watchdog({"status": "UNAVAILABLE"}))
    assert unread["level"] == "info" and unread["glance"] == "Not measured"
    assert hf.machine_item(None)["glance"] == "Not measured"


def test_watchdog_source_passes_the_machine_memory_through(tmp_path):
    now = datetime(2026, 11, 15, 10, 0, tzinfo=timezone.utc)
    f = tmp_path / "status.json"
    f.write_text(json.dumps({"checked_at": now.isoformat(), "platform": "ok", "interval_seconds": 120,
                             "machine_memory": HIGH}), encoding="utf-8")
    assert watchdog_source(f, lambda: now)()["machine_memory"] == HIGH
    f.write_text(json.dumps({"checked_at": now.isoformat(), "platform": "ok"}), encoding="utf-8")
    assert watchdog_source(f, lambda: now)()["machine_memory"] is None

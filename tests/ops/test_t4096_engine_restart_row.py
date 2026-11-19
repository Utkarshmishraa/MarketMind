"""T-4096 (18 Nov 2026 07:55 IST): every app container started again in the middle of a backtest rebuild; no row said
that Docker's engine had restarted, and it took a search of the Windows logs to find the display-driver timeout
(LiveKernelEvent 117) 19 s before it. Now a restart of the Docker engine or the WSL VM is one incident row that names
the Windows events just before it, and docs/ARCHITECTURE.md no longer carries a hand-kept "live build" commit (it
still named df5c5069c of 14 Nov on 19 Nov; a line that needs an edit with every release goes stale).

Fixed container rows and fixed event rows: no Docker, no event log. Old code: no such row, and the stale commit."""
from __future__ import annotations

import importlib.util
import re
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("watchdog_t4096", ROOT / "deploy" / "docker" / "watchdog.py")
wd = importlib.util.module_from_spec(spec)
spec.loader.exec_module(wd)

BEFORE, AFTER = "2026-11-18T01:13:20.5Z", "2026-11-18T02:25:45.1Z"      # 02:25:45 UTC = 07:55:45 IST
AT = datetime(2026, 11, 18, 2, 25, 45, tzinfo=timezone.utc).timestamp()
SERVICES = tuple(s["name"] for s in wd.SERVICES if s.get("project") != "feed" and s["name"] != "ai")   # the one list


def ids(started: str, **other) -> dict:
    rows = {s: {"id": f"c-{s}", "started_at": started, "restart_count": 0, "image": f"marketmind/{s}:d2ecb501"} for s in SERVICES}
    rows.update(other)
    return rows


def event(seconds_before: float, provider: str, eid: int, message: str = "", level: str = "Error") -> dict:
    return {"at": AT - seconds_before, "provider": provider, "id": eid, "level": level, "message": message}


EVENTS = [
    event(18, "Windows Error Reporting", 1001, "Fault bucket , type 0 Event Name: LiveKernelEvent Response: Not available P1: 117 P2: ffff", "Information"),
    event(18, "Windows Error Reporting", 1001, "Fault bucket , type 0 Event Name: BlueScreen Response: Not available P1: 116", "Information"),
    event(200, "Application Hang", 1002, "The program claude.exe stopped interacting with Windows"),
    event(18, "Display", 4101, "Display driver nvlddmkm stopped responding and has successfully recovered.", "Warning"),
    event(3000, "Kernel-Power", 41, "old: outside the window"),
]


def step(now, prev, state=None, **kw):
    new = {}
    return wd.engine_restart_step(now, prev, state or {}, new, **kw), new


def test_the_engine_restart_of_18_nov_is_one_row_with_the_windows_events_before_it():
    asked = []

    def events(at):
        asked.append(at)
        return EVENTS
    actions, state = step(ids(AFTER), ids(BEFORE), events_fn=events)
    assert asked == [AT] and len(actions) == 1 and actions[0]["action"] == "report" and actions[0]["service"] == "docker-engine"
    line = actions[0]["reason"]
    assert line.startswith(f"Docker started {len(SERVICES)} services again in their old containers at 07:55:45 IST ({', '.join(sorted(SERVICES))})")
    assert "the Docker engine or the WSL VM restarted (not a deploy, not a restart by this watchdog)" in line
    assert "Windows just before it: 07:55:27 Windows Error Reporting 1001 (LiveKernelEvent 117); " in line
    assert "07:55:27 Windows Error Reporting 1001 (BlueScreen 116); 07:55:27 Display 4101" in line
    assert "Application Hang 1002" in line and "Kernel-Power" not in line, "the telling ones first; nothing older than 10 min"
    again, _ = step(ids(AFTER), ids(AFTER), state, events_fn=events)        # the next run: nothing new
    assert again == [] and len(asked) == 1
    same, _ = step(ids(AFTER), ids(BEFORE), state, events_fn=events)        # a state not saved in between: said once
    assert same == []


def test_a_deploy_a_new_container_a_crash_or_a_restart_of_one_service_is_not_an_engine_restart():
    fresh = {s: {**row, "id": f"new-{s}"} for s, row in ids(AFTER).items()}
    assert wd.engine_restart(fresh, ids(BEFORE)) is None, "a deploy or the morning start: new containers"
    one = ids(BEFORE)
    one["ideas"] = {**one["ideas"], "started_at": AFTER, "restart_count": 1}
    assert wd.engine_restart(one, ids(BEFORE)) is None, "one service alone: a crash or a restart by hand"
    apart = ids(BEFORE)
    for n, svc in enumerate(SERVICES[:3]):
        apart[svc] = {**apart[svc], "started_at": f"2026-11-18T0{2 + n}:25:45Z"}
    assert wd.engine_restart(apart, ids(BEFORE)) is None, "an hour apart: not one restart"
    assert wd.engine_restart(ids(AFTER), {}) is None and wd.engine_restart({}, ids(BEFORE)) is None
    planned, state = step(ids(AFTER), ids(BEFORE), deploy_note="deploy d2ecb501", events_fn=lambda at: EVENTS)
    assert planned == [] and state["engine_restart"]["at"] == AT, "inside a deploy: its own restart, never reported later"
    marked, _ = step(ids(AFTER), ids(BEFORE), mark=("deploy d2ecb501", AT + 30), events_fn=lambda at: EVENTS)
    assert marked == []


def test_no_event_and_unreadable_logs_are_said_plainly():
    quiet, _ = step(ids(AFTER), ids(BEFORE), events_fn=lambda at: [])
    assert quiet[0]["reason"].endswith("No Windows error, crash or power event in the 10 minutes before it.")
    unread, _ = step(ids(AFTER), ids(BEFORE), events_fn=lambda at: None)
    assert unread[0]["reason"].endswith("The Windows event logs could not be read.")
    dry, _ = step(ids(AFTER), ids(BEFORE))                                  # a dry run reads no log
    assert dry[0]["reason"].endswith("The Windows event logs could not be read.")


def test_the_event_lines_of_the_reader_are_parsed_and_a_broken_line_is_skipped():
    text = (f"{AT - 18:.0f}\tWindows Error Reporting\t1001\tInformation\tFault bucket , type 0 Event Name: LiveKernelEvent P1: 117\n"
            "not a row\n"
            f"{AT - 60:.0f}\tMicrosoft-Windows-Kernel-Power\t41\tCritical\tThe system has rebooted without cleanly shutting down first.\n")
    rows = wd.parse_windows_events(text)
    assert [(r["provider"], r["id"]) for r in rows] == [("Windows Error Reporting", 1001), ("Microsoft-Windows-Kernel-Power", 41)]
    words = wd.windows_event_words(rows, AT)
    assert "Windows Error Reporting 1001 (LiveKernelEvent 117)" in words and "Microsoft-Windows-Kernel-Power 41" in words


def test_the_watchdog_run_asks_it_and_never_reads_the_event_log_in_a_test_or_a_dry_run():
    src = (ROOT / "deploy" / "docker" / "watchdog.py").read_text(encoding="utf-8")
    call = src.split("actions += engine_restart_step(", 1)[1].split("except Exception", 1)[0]
    assert 'events_fn=windows_events if os.name == "nt" and data_root == DATA_ROOT and not dry_run else None' in call


def test_the_architecture_file_names_no_hand_kept_live_build():
    head = (ROOT / "docs" / "ARCHITECTURE.md").read_text(encoding="utf-8").split("## 1.", 1)[0]
    assert not re.search(r"live build:\*\*\s*`[0-9a-f]{7,40}`", head), "a commit written by hand goes stale with the next release"
    assert "MARKETMIND_BUILD_SHA" in head and "desired.json" in head, "where the live build is read instead"

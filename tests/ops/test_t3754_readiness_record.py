"""T-3754 (slice): scripts/readiness_record.py states the six readiness gates from what is already recorded. Fixture files and a
fake live read, a fixed clock: no live app, no Docker. The rule under test: PASS only with evidence, an unread or unknown
criterion keeps a gate at PARTIAL, a FAIL anywhere is FAIL, and the history counts the days without a FAIL in a row."""
from __future__ import annotations

import importlib.util
import json
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("readiness_record_t3754", ROOT / "scripts" / "readiness_record.py")
rr = importlib.util.module_from_spec(spec)
sys.modules["readiness_record_t3754"] = rr
spec.loader.exec_module(rr)

IST = timezone(timedelta(hours=5, minutes=30))
NOW = datetime(2026, 11, 19, 18, 30, tzinfo=IST)
DAY = date(2026, 11, 19)


def put(root: Path, rel: Path, text: str) -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def jsonl(*rows: dict) -> str:
    return "".join(json.dumps(r) + "\n" for r in rows)


def good_world(root: Path) -> None:
    put(root, rr.CALENDAR, json.dumps({"year": 2026, "sources": ["x"], "holidays": ["2026-01-26"],
                                       "years": [{"year": 2027, "sources": ["nse"], "holidays": ["2027-01-26", "2027-03-04"]}]}))
    put(root, rr.WATCHDOG_STATUS, json.dumps({"checked_at": "2026-11-19T12:59:30+00:00", "interval_seconds": 60,
                                              "disk": {"level": "ok", "free_gb": 188.0}, "required_failing": []}))
    put(root, rr.DEPLOY_LOG, "2026-11-19T09:09:00+05:30\ta85f0aa31\tcollector\tPARTIAL: x\tdir\tdeploy-in-session/gate\n"
                              "2026-11-19T16:04:37+05:30\t9cc2dd053\tall\tDEPLOYED, smoke passed\tdir\tdeploy/gate\n")
    put(root, rr.VOLUME_COPIES, jsonl({"at": "2026-11-19T12:36:38Z", "mode": "external-copy", "day": "2026-11-19", "ok": True}))
    put(root, rr.SNAPSHOT_LOG, jsonl({"at": "2026-11-16T01:00:00Z", "event": "external_drill", "exit": 0, "detail": "restored"}))
    put(root, rr.IMAGE_SCANS, jsonl({"at": "2026-11-18T10:00:00+05:30", "image": "a", "status": "OK", "critical": 0}))


MEASURES = {"measures": [{"id": "capture", "status": "measured", "level": "info"},
                         {"id": "freshness", "status": "measured", "level": "info"},
                         {"id": "alerts", "status": "measured", "level": "info"}]}


def rows(root: Path, reliability=MEASURES):
    return rr.build(rr.Sources(root=root, get=(lambda path: reliability) if reliability is not None else None, now=NOW))


def state(all_rows, name: str) -> str:
    return next(r.state for r in all_rows if r.name == name)


def test_every_recorded_criterion_can_pass_but_no_gate_reads_pass_while_a_criterion_is_unread(tmp_path):
    good_world(tmp_path)
    got = rows(tmp_path)
    assert {r.state for r in got if r.state != "NOT READ"} == {"PASS"}, [(r.name, r.state, r.evidence) for r in got if r.state not in ("PASS", "NOT READ")]
    verdict = rr.gate_states(got)
    assert verdict["Recovery"] == "PASS"                                   # nothing unread in this gate
    assert verdict["Data"] == verdict["Alerts"] == verdict["Operations"] == verdict["Security"] == "PARTIAL"
    assert verdict["Evidence labelling"] == "PARTIAL"                      # only unread criteria: never PASS


def test_a_missing_source_is_unknown_never_a_pass(tmp_path):
    got = rows(tmp_path, reliability=None)                                 # nothing recorded, no live read
    assert {r.state for r in got if r.state != "NOT READ"} == {"UNKNOWN"}
    assert state(got, "host watchdog running") == "UNKNOWN" and state(got, "capture complete against the session minutes") == "UNKNOWN"
    assert "PASS" not in {r.state for r in got}


def test_the_2027_calendar_gap_is_a_fail_with_the_reason(tmp_path):
    good_world(tmp_path)
    put(tmp_path, rr.CALENDAR, json.dumps({"year": 2026, "sources": ["x"], "holidays": ["2026-01-26"], "years": []}))
    row = next(r for r in rows(tmp_path) if r.name == "2027 exchange calendar verified")
    assert row.state == "FAIL" and "no 2027 section" in row.evidence


def test_a_reliability_measure_over_its_limit_fails_and_an_unmeasured_one_is_unknown(tmp_path):
    good_world(tmp_path)
    reliability = {"measures": [{"id": "capture", "status": "measured", "level": "watch", "why": "labelled gaps in option chains"},
                                {"id": "freshness", "status": "not_measured", "level": "info", "why": "no quotes yet"},
                                {"id": "alerts", "status": "measured", "level": "info"}]}
    got = rows(tmp_path, reliability)
    assert state(got, "capture complete against the session minutes") == "FAIL"
    assert state(got, "no decision on a stale quote") == "UNKNOWN"
    assert rr.gate_states(got)["Data"] == "FAIL"


def test_a_stale_watchdog_a_full_disk_and_a_failing_service_each_fail(tmp_path):
    good_world(tmp_path)
    put(tmp_path, rr.WATCHDOG_STATUS, json.dumps({"checked_at": "2026-11-19T10:00:00+00:00", "interval_seconds": 60,
                                                  "disk": {"level": "warn", "free_gb": 15}, "required_failing": ["market-data"]}))
    got = rows(tmp_path)
    assert state(got, "host watchdog running") == "FAIL" and state(got, "disk space above its warning line") == "FAIL"
    failing = next(r for r in got if r.name == "every required service healthy")
    assert failing.state == "FAIL" and "market-data" in failing.evidence


def test_two_in_session_deploys_on_one_day_fail_and_the_day_is_named(tmp_path):
    good_world(tmp_path)
    put(tmp_path, rr.DEPLOY_LOG, "2026-11-18T09:09:00+05:30\ta\tall\tDEPLOYED\td\tdeploy-in-session/gate\n"
                                 "2026-11-18T11:30:00+05:30\tb\tall\tDEPLOYED\td\tdeploy-in-session/gate\n"
                                 "2026-11-18T16:30:00+05:30\tc\tall\tDEPLOYED\td\tdeploy/gate\n")
    row = next(r for r in rows(tmp_path) if r.name == "at most one in-session deploy a day")
    assert row.state == "FAIL" and "2026-11-18 (2)" in row.evidence


def test_the_scan_that_needs_a_login_fails_and_an_old_scan_fails(tmp_path):
    good_world(tmp_path)
    put(tmp_path, rr.IMAGE_SCANS, jsonl({"at": "2026-11-15T10:00:00+05:30", "image": "marketmind/server:prod", "status": "LOGIN_REQUIRED",
                                         "critical": None}))
    row = next(r for r in rows(tmp_path) if r.name == "image and dependency scan working")
    assert row.state == "FAIL" and "LOGIN_REQUIRED" in row.evidence
    put(tmp_path, rr.IMAGE_SCANS, jsonl({"at": "2026-11-01T10:00:00+05:30", "image": "a", "status": "OK", "critical": 0}))
    row = next(r for r in rows(tmp_path) if r.name == "image and dependency scan working")
    assert row.state == "FAIL" and "days old" in row.evidence


def test_recovery_needs_a_passed_drill_in_the_last_8_days_and_a_fresh_verified_copy(tmp_path):
    good_world(tmp_path)
    put(tmp_path, rr.SNAPSHOT_LOG, jsonl({"at": "2026-11-19T01:22:00Z", "event": "external_drill", "exit": None,
                                          "detail": "not started: 113 min left before the hold", "state": "waiting"}))
    drill = next(r for r in rows(tmp_path) if r.name == "restore from the external drive proven weekly")
    assert drill.state == "FAIL" and "no drill has passed" in drill.evidence
    put(tmp_path, rr.SNAPSHOT_LOG, jsonl({"at": "2026-11-05T01:22:00Z", "event": "external_drill", "exit": 0, "detail": "ok"}))
    assert state(rows(tmp_path), "restore from the external drive proven weekly") == "FAIL"           # 14 days old
    put(tmp_path, rr.VOLUME_COPIES, jsonl({"at": "2026-11-17T12:36:38Z", "mode": "external-copy", "day": "2026-11-17", "ok": True}))
    assert state(rows(tmp_path), "nightly volume copy verified on the external drive") == "FAIL"      # 54 h old


def watchdog_at(root: Path, now: datetime, ok: bool = True) -> None:
    checked = now - timedelta(seconds=30) if ok else now - timedelta(hours=9)
    put(root, rr.WATCHDOG_STATUS, json.dumps({"checked_at": checked.isoformat(), "interval_seconds": 60,
                                              "disk": {"level": "ok"}, "required_failing": []}))


def test_the_record_is_written_once_a_day_with_the_streak_of_days_without_a_fail(tmp_path):
    good_world(tmp_path)
    src = rr.Sources(root=tmp_path, get=lambda path: MEASURES, now=NOW)
    path, row = rr.record(src, DAY)
    text = path.read_text(encoding="utf-8")
    assert path.name == "readiness-2026-11-19.md" and "| Recovery | PASS |" in text and "| Data | PARTIAL |" in text
    assert "NOT READ" in text and row["streak"] == 1
    history = tmp_path / rr.REVIEWS / "readiness-history.jsonl"
    for days, hours in ((1, 0), (1, 1)):          # the second day twice: the later run replaces the day's row
        later = NOW + timedelta(days=days, hours=hours)
        watchdog_at(tmp_path, later)
        _, second = rr.record(rr.Sources(root=tmp_path, get=lambda path: MEASURES, now=later), DAY + timedelta(days=days))
    assert second["streak"] == 2
    assert len(history.read_text(encoding="utf-8").splitlines()) == 2
    third_day = NOW + timedelta(days=2)
    watchdog_at(tmp_path, third_day, ok=False)    # the watchdog stopped: a FAIL ends the streak
    _, third = rr.record(rr.Sources(root=tmp_path, get=lambda path: MEASURES, now=third_day), DAY + timedelta(days=2))
    assert third["gates"]["Operations"] == "FAIL" and third["streak"] == 0

"""T-1516 System > Storage, the read model: GET /api/operations/storage from the host's storage.json (fixture body):
urgency (a failed or old copy and low disk headroom = act now, first), growth per day from the daily samples, a store
holding more days than its rule, a missing store, the survey file missing, the cache and the route."""
from __future__ import annotations

import asyncio
import json
import os
from datetime import datetime, timezone

from fastapi import FastAPI
from fastapi.testclient import TestClient

from orchestrator import storage_view as sv

NOW = datetime(2026, 10, 23, 17, 0, tzinfo=timezone.utc)   # 22:30 IST
GB = 2 ** 30


def store(sid: str, **kw) -> dict:
    return {"id": sid, "name": sid.title(), "holds": f"{sid} rows", "volumes": ["replay-data"], "state": "ok",
            "bytes": 10 * 2 ** 20, "files": 3, "first_day": "2026-10-15", "last_day": "2026-10-23", "span_days": 9,
            "retention": {"text": "kept forever: never pruned", "setting": None, "value": None, "forever": True}, **kw}


def body(**kw) -> dict:
    base = {
        "written_at": NOW.isoformat(),
        "survey": {"measured_at": "2026-10-23T16:00:00+00:00", "day": "2026-10-23",
                   "stores": [store("tapes"), store("decisions")], "volumes": {},
                   "disk": {"free_bytes": 200 * GB, "total_bytes": 1000 * GB}},
        "backups": {"after_close": {"state": "ok", "at": "2026-10-23T15:00:02Z", "ok": True, "last_ok_at": "2026-10-23T15:00:02Z"},
                    "safety": {"state": "ok", "at": "2026-10-23T09:30:01Z", "ok": True, "last_ok_at": "2026-10-23T09:30:01Z"},
                    "nightly": {"state": "ok", "at": "2026-10-22T23:00:01Z", "ok": True, "last_ok_at": "2026-10-22T23:00:01Z"},
                    "external": {"state": "ok", "at": "2026-10-22T23:21:50Z", "detail": "copied"}},
        "backup_disk": {"free_bytes": 300 * GB, "total_bytes": 900 * GB},
        "policy": {"after_close_keep_days": 5, "snapshot_keep": 1, "disk_warn_gb": 20},
        "history": [{"day": "2026-10-20", "stores": {"tapes": 4 * 2 ** 20}}, {"day": "2026-10-23", "stores": {"tapes": 10 * 2 ** 20}}],
    }
    return {**base, **kw}


def test_storage_view_calm_when_copies_current_and_disks_have_room():
    view = sv.build_view(body(), NOW)
    assert view["level"] == "ok" and view["headline"] == "All copies are current and the disks have room."
    tapes = next(s for s in view["stores"] if s["id"] == "tapes")
    assert tapes["growth_bytes_per_day"] == 2 * 2 ** 20 and tapes["growth_basis"].startswith("measured: 6.0 MB in 3 days")
    docker = next(d for d in view["disks"] if d["id"] == "docker")
    assert docker["headroom_days"] == round(200 * GB / (2 * 2 ** 20), 1) and docker["level"] == "ok"
    backup = next(d for d in view["disks"] if d["id"] == "backup")
    assert backup["growth_bytes_per_day"] == 6 * 2 * 2 ** 20               # 5 after-close days + 1 snapshot grow with it
    assert view["total_bytes"] == 20 * 2 ** 20 and view["read_only"] is True


def test_storage_view_failed_copy_is_act_now_and_first():
    raw = body()
    raw["backups"]["nightly"] = {"state": "failed", "at": "2026-10-22T23:00:01Z", "ok": False, "last_ok_at": "2026-10-21T23:00:04Z",
                                 "detail": "snapshot failed; kept for inspection"}
    view = sv.build_view(raw, NOW)
    assert view["level"] == "act" and view["backups"][0]["id"] == "nightly"
    first = view["backups"][0]
    assert (first["level"], first["word"]) == ("act", "Failed") and "last good 22 Oct 04:30" in first["why"]
    assert view["headline"].startswith("Act now: Nightly snapshot: the last run at 23 Oct 04:30 failed")


def test_storage_view_old_copy_is_act_now_safety_quiet_outside_session():
    raw = body()
    raw["backups"]["after_close"] = {"state": "ok", "at": "2026-10-21T15:00:00Z", "ok": True, "last_ok_at": "2026-10-21T15:00:00Z"}
    view = sv.build_view(raw, NOW)
    after = next(b for b in view["backups"] if b["id"] == "after_close")
    assert (after["level"], after["word"]) == ("act", "Old") and "50 h old" in after["why"]
    # the hourly safety copy is 7.5 h old at 22:30 IST: normal outside 10:00-16:00
    assert next(b for b in view["backups"] if b["id"] == "safety")["level"] == "ok"
    # ...but at 13:00 IST on a trading day the same copy is act now
    noon = datetime(2026, 10, 23, 7, 30, tzinfo=timezone.utc)
    raw["backups"]["safety"]["last_ok_at"] = raw["backups"]["safety"]["at"] = "2026-10-23T04:00:00Z"
    safety = next(b for b in sv.build_view(raw, noon, trading_day=lambda d: True)["backups"] if b["id"] == "safety")
    assert safety["level"] == "act"
    holiday = next(b for b in sv.build_view(raw, noon, trading_day=lambda d: False)["backups"] if b["id"] == "safety")
    assert holiday["level"] == "ok"


def test_storage_view_low_headroom_is_act_now():
    raw = body()
    raw["survey"]["disk"] = {"free_bytes": 20 * 2 ** 20 + 30 * GB, "total_bytes": 100 * GB}
    raw["history"] = [{"day": "2026-10-22", "stores": {"tapes": 0}}, {"day": "2026-10-23", "stores": {"tapes": 3 * GB}}]
    view = sv.build_view(raw, NOW)
    assert view["disks"][0]["id"] == "docker" and view["disks"][0]["level"] == "act"
    assert "full in about 10 days" in view["disks"][0]["why"] and view["level"] == "act"
    raw["survey"]["disk"]["free_bytes"] = 5 * GB                                 # under the disk guard's 20 GB
    assert "only 5.0 GB free" in sv.build_view(raw, NOW)["disks"][0]["why"]


def test_storage_view_missing_failed_and_over_rule_stores_are_check_and_first():
    raw = body()
    raw["survey"]["stores"] = [
        store("tapes"),
        store("news", state="missing", reason="volume aiad-state is not mounted or does not exist"),
        store("spool", span_days=8, retention={"text": "days older than 3 days are removed", "setting": "signal_engine.yaml data.spool_keep_days",
                                               "value": 3, "forever": False}),
        store("broken", state="failed", reason="OperationalError: no such table"),
    ]
    view = sv.build_view(raw, NOW)
    assert [s["id"] for s in view["stores"]] == ["news", "spool", "broken", "tapes"]
    assert view["stores"][0]["why"].startswith("not found: volume aiad-state")
    assert "holds 8 days but its rule keeps 3" in view["stores"][1]["why"]
    assert view["stores"][2]["why"].startswith("could not be read") and view["level"] == "check"
    assert view["stores"][1]["retention_setting"] == "signal_engine.yaml data.spool_keep_days"


def test_storage_view_growth_falls_back_to_dated_files_then_unknown():
    growth, basis = sv.store_growth("x", [], {"2026-10-17": 700, "2026-10-22": 700, "2026-10-23": 999}, "2026-10-23")
    assert growth == 200 and basis == "estimated from the dated files of the last 7 days"   # today is incomplete: left out
    assert sv.store_growth("x", [], None, "2026-10-23") == (None, "needs two days of measurements")


def test_storage_view_no_file_and_stale_survey_say_why():
    view = sv.build_view(None, NOW, body_error="the watchdog has not written it on this machine")
    assert view["level"] == "check" and view["stores"] == [] and "not written it" in view["problems"][0]["text"]
    raw = body()
    raw["survey"]["measured_at"] = "2026-10-21T16:00:00+00:00"
    raw["survey_error"] = "the survey failed (exit 1): boom"
    texts = [p["text"] for p in sv.build_view(raw, NOW)["problems"]]
    assert texts[0].startswith("the sizes were measured 49 h ago") and "boom" in texts[1]


def test_storage_view_cached_off_loop_and_served(tmp_path):
    path = tmp_path / "storage.json"
    path.write_text(json.dumps(body()), encoding="utf-8")
    clock = [100.0]
    view = sv.StorageView(path, ttl=60, now=lambda: NOW, monotonic=lambda: clock[0])

    async def twice():
        return await asyncio.gather(view.get(), view.get())

    a, b = asyncio.run(twice())
    assert view.builds == 1 and a["level"] == b["level"] == "ok"
    clock[0] += 61
    asyncio.run(view.get())
    assert view.builds == 2
    app = FastAPI()
    app.include_router(sv.build_router(sv.StorageView(tmp_path / "absent.json", now=lambda: NOW)))
    got = TestClient(app).get("/api/operations/storage").json()
    assert got["schema"] == "mm.storage_view.v1" and got["level"] == "check" and got["problems"]


def test_storage_view_thresholds_come_from_the_catalogue():
    th = sv.thresholds()
    assert th["headroom_act_days"] == 14 and th["safety_window_ist"] == ["10:00", "16:00"]


# The web's mocked body (mia/web/tests/fixtures/t1516-storage-view.json, used by the Vitest model test and the Playwright
# spec) is THIS service's answer for a fixed body and clock, so the UI is never tested on a shape the service cannot
# send. Regenerate with T1516_WRITE_FIXTURE=1 after a deliberate change of the view.
WEB_FIXTURE = sv.CATALOGUE.parents[1] / "web" / "tests" / "fixtures" / "t1516-storage-view.json"


def fixture_body() -> dict:
    raw = body()
    raw["backups"]["nightly"] = {"state": "failed", "at": "2026-10-22T23:00:01Z", "ok": False,
                                 "last_ok_at": "2026-10-21T23:00:04Z", "detail": "snapshot failed; the folder is kept for inspection"}
    raw["backups"]["external"] = {"state": "waiting", "at": "2026-10-22T23:21:50Z",
                                  "detail": "External drive E: not connected: 2 day(s) waiting."}
    raw["survey"]["stores"] = [
        store("decisions", name="Decisions, ideas and alerts", holds="every decision, idea and alert", volumes=["orchestrator-state"],
              bytes=90 * 2 ** 20, files=1, dates_from="the database's own dates"),
        store("news", name="News (AI service)", volumes=["aiad-state"], state="missing",
              reason="volume aiad-state is not mounted or does not exist",
              retention={"text": "stories not seen for 30 days are removed after each news run (code default)",
                         "setting": "AIAD_NEWS_RETENTION_DAYS (container setting, code default 30)", "value": 30, "forever": False}),
        store("spool", name="Tick spool", bytes=1300 * 2 ** 20, files=98, first_day="2026-10-17", span_days=7, days_with_data=6,
              dates_from="the dates in the file names",
              recent_bytes_by_day={"2026-10-20": 140 * 2 ** 20, "2026-10-21": 150 * 2 ** 20},
              retention={"text": "days older than 3 days are removed once their bars are verified",
                         "setting": "signal_engine.yaml data.spool_keep_days", "value": 3, "forever": False},
              cleanup={"state": "ok", "at": "2026-10-16T10:30:00+00:00", "expected_hours": 36, "removed": 1,
                       "compacted_late": 0, "failed": [], "kept_uncompacted": [],
                       "by": "the live-signals engine, once a day after the close (every day, weekends too)"}),   # T-1551
        store("tapes", name="Quote tapes (live sessions)", bytes=175 * 2 ** 20, files=24, days_with_data=7,
              dates_from="the dates in the file names"),
        store("backtest", name="Backtest cache", bytes=2600 * 2 ** 20, files=16526, first_day="2016-10-21",
              last_day="2026-10-22", span_days=3654),
    ]
    raw["history"] = [{"day": "2026-10-20", "stores": {"tapes": 160 * 2 ** 20, "decisions": 80 * 2 ** 20}},
                      {"day": "2026-10-23", "stores": {"tapes": 175 * 2 ** 20, "decisions": 90 * 2 ** 20}}]
    return raw


def test_storage_view_web_fixture_is_the_service_answer():
    view = sv.build_view(fixture_body(), NOW, th=sv.thresholds())
    text = json.dumps(view, indent=1, sort_keys=True) + "\n"
    if os.getenv("T1516_WRITE_FIXTURE") == "1":
        WEB_FIXTURE.write_text(text, encoding="utf-8", newline="\n")
    assert WEB_FIXTURE.read_text(encoding="utf-8") == text
    assert view["level"] == "act" and view["backups"][0]["id"] == "nightly" and view["stores"][0]["id"] == "news"

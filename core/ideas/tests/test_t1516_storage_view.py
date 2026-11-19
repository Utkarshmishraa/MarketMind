"""T-1516 System > Storage, the read model: GET /api/ideas/operations/storage from the host's storage.json (fixture body):
urgency (a failed or old copy and low disk headroom = act now, first), growth per day from the daily samples, a store
holding more days than its rule, a missing store, the survey file missing, the cache and the route."""
from __future__ import annotations

import asyncio
import json
import os
from datetime import datetime, timezone

from fastapi import FastAPI
from fastapi.testclient import TestClient

from ideas import storage_view as sv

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
        "host_drive": {"drive": "D:", "free_bytes": 200 * GB, "total_bytes": 1000 * GB, "measured_at": NOW.isoformat(),
                       "folders": {}, "folders_day": None, "folders_growth_bytes_per_day": None, "folders_trend_days": 0},
        "policy": {"after_close_keep_days": 5, "snapshot_keep": 1, "disk_warn_gb": 20},
        "history": [{"day": "2026-10-20", "stores": {"tapes": 4 * 2 ** 20}}, {"day": "2026-10-23", "stores": {"tapes": 10 * 2 ** 20}}],
    }
    return {**base, **kw}


def test_storage_view_calm_when_copies_current_and_disks_have_room():
    view = sv.build_view(body(), NOW)
    assert view["level"] == "ok" and view["headline"] == "All copies are current and the disks have room."
    tapes = next(s for s in view["stores"] if s["id"] == "tapes")
    assert tapes["growth_bytes_per_day"] == 2 * 2 ** 20 and tapes["growth_basis"].startswith("measured: 6.0 MB in 3 days")
    drive = next(d for d in view["disks"] if d["id"] == "drive")
    assert drive["headroom_days"] == round(200 * GB / (2 * 2 ** 20), 1) and drive["level"] == "ok"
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


def test_a_failed_external_copy_says_failed_not_never():
    raw = body()
    raw["backups"]["external"] = {"state": "failed", "at": "2026-10-22T23:21:50Z", "last_ok_at": "2026-10-21T23:20:00Z",
                                  "detail": "the copy to E: failed: the drive filled up; run Copy-BackupToDrive again"}
    row = next(r for r in sv.build_view(raw, NOW)["backups"] if r["id"] == "external")
    assert (row["level"], row["word"]) == ("act", "Failed") and "filled up" in row["why"]
    raw["backups"]["external"] = {"state": "none"}
    never = next(r for r in sv.build_view(raw, NOW)["backups"] if r["id"] == "external")
    assert (never["level"], never["word"]) == ("check", "Never")
    # T-3809: the newest nightly run still on its way to a step reads Running (old code: "Never", a check)
    raw["backups"]["external"] = {"state": "running", "at": "2026-10-22T23:00:00Z",
                                  "detail": "restore check: the nightly run that started 23 Oct 04:30 IST has not reached it yet"}
    running = next(r for r in sv.build_view(raw, NOW)["backups"] if r["id"] == "external")
    assert (running["level"], running["word"]) == ("ok", "Running") and "has not reached it yet" in running["why"]


def test_storage_view_old_copy_is_act_now_safety_quiet_outside_session():
    raw = body()
    raw["backups"]["after_close"] = {"state": "ok", "at": "2026-10-21T15:00:00Z", "ok": True, "last_ok_at": "2026-10-21T15:00:00Z"}
    view = sv.build_view(raw, NOW)
    after = next(b for b in view["backups"] if b["id"] == "after_close")
    assert (after["level"], after["word"]) == ("act", "Old")
    assert "the copy after the Fri 23 Oct close is missing" in after["why"] and after["expected_session"] == "2026-10-23"
    # the hourly safety copy is 7.5 h old at 22:30 IST: normal outside 10:00-16:00
    assert next(b for b in view["backups"] if b["id"] == "safety")["level"] == "ok"
    # ...but at 13:00 IST on a trading day (Fri 23 Oct 2026) the same copy is act now
    noon = datetime(2026, 10, 23, 7, 30, tzinfo=timezone.utc)
    raw["backups"]["safety"]["last_ok_at"] = raw["backups"]["safety"]["at"] = "2026-10-23T04:00:00Z"
    safety = next(b for b in sv.build_view(raw, noon)["backups"] if b["id"] == "safety")
    assert safety["level"] == "act"
    # Tue 20 Oct 2026 is an NSE holiday (Dussehra, NSE/FAOP/71777): no safety copy is expected at 13:00
    holiday_noon = datetime(2026, 10, 20, 7, 30, tzinfo=timezone.utc)
    holiday = next(b for b in sv.build_view(raw, holiday_noon)["backups"] if b["id"] == "safety")
    assert holiday["level"] == "ok"


# ── T-2597 (Sun 1 Nov 2026: "After-close copy old (the last good copy is 41 h old (30 Oct 16:15); expected within
# 30 h)"): the after-close copy is due once per SESSION (core/shared/session.py, the cited NSE calendar), never by
# wall-clock hours. Fixed clocks; the real session schedule and calendar.
def _ist(y: int, mo: int, d: int, h: int, mi: int) -> datetime:
    return datetime(y, mo, d, h, mi, tzinfo=sv.IST)


def _after_close(copy_at: datetime, now: datetime) -> dict:
    raw = body()
    stamp = copy_at.astimezone(timezone.utc).isoformat()
    raw["backups"]["after_close"] = {"state": "ok", "at": stamp, "ok": True, "last_ok_at": stamp}
    return next(b for b in sv.build_view(raw, now)["backups"] if b["id"] == "after_close")


FRI_COPY = _ist(2026, 10, 30, 16, 15)   # Fri 30 Oct 2026, the last session before the weekend


def test_t2597_friday_copy_is_current_over_the_weekend_and_monday_morning():
    for now in (_ist(2026, 10, 31, 12, 0), _ist(2026, 11, 1, 9, 15), _ist(2026, 11, 1, 21, 30), _ist(2026, 11, 2, 9, 0)):
        row = _after_close(FRI_COPY, now)
        assert (row["level"], row["word"]) == ("ok", "Done"), (now, row["why"])
        assert row["expected_session"] == "2026-10-30" and "after the Fri 30 Oct close" in row["why"]


def test_t2597_monday_without_a_monday_copy_is_old_after_its_due_time():
    assert _after_close(FRI_COPY, _ist(2026, 11, 2, 18, 0))["level"] == "ok"     # before the F&O close + 150 m (18:10)
    row = _after_close(FRI_COPY, _ist(2026, 11, 2, 18, 11))
    assert (row["level"], row["word"]) == ("act", "Old") and row["expected_session"] == "2026-11-02"
    assert "the copy after the Mon 02 Nov close is missing" in row["why"]
    # a copy taken that day BEFORE the close (a manual run at 10:00) is not the after-close copy
    assert _after_close(_ist(2026, 11, 2, 10, 0), _ist(2026, 11, 2, 18, 11))["word"] == "Old"
    assert _after_close(_ist(2026, 11, 2, 16, 12), _ist(2026, 11, 2, 18, 11))["word"] == "Done"


def test_t2597_mid_week_nse_holiday_never_makes_the_copy_old():
    # Tue 20 Oct 2026 is an NSE trading holiday (NSE/FAOP/71777, core/config/market_calendar.json): Monday's copy
    # stays the current one through Tuesday and into Wednesday morning
    monday = _ist(2026, 10, 19, 16, 15)
    for now in (_ist(2026, 10, 20, 22, 0), _ist(2026, 10, 21, 9, 0)):
        row = _after_close(monday, now)
        assert (row["level"], row["expected_session"]) == ("ok", "2026-10-19"), (now, row["why"])


def test_t2597_an_unverified_calendar_day_reads_cannot_tell():
    # 2027 has no verified NSE holiday list yet: never "current", never "old"
    row = _after_close(_ist(2026, 12, 31, 16, 15), _ist(2027, 1, 1, 20, 0))
    assert (row["level"], row["word"]) == ("check", "Cannot tell")
    assert "not verified" in row["why"] and "expected_session" not in row
    raw = body()
    raw["backups"]["safety"] = {"state": "ok", "at": "2027-01-01T03:30:00Z", "ok": True, "last_ok_at": "2027-01-01T03:30:00Z"}
    safety = next(b for b in sv.build_view(raw, _ist(2027, 1, 1, 13, 0))["backups"] if b["id"] == "safety")
    assert (safety["level"], safety["word"]) == ("check", "Cannot tell")


def test_storage_view_low_headroom_is_act_now():
    raw = body()
    raw["host_drive"].update(free_bytes=20 * 2 ** 20 + 30 * GB, total_bytes=100 * GB)
    raw["history"] = [{"day": "2026-10-22", "stores": {"tapes": 0}}, {"day": "2026-10-23", "stores": {"tapes": 3 * GB}}]
    view = sv.build_view(raw, NOW)
    assert view["disks"][0]["id"] == "drive" and view["disks"][0]["level"] == "act"
    assert "full in about 10 days" in view["disks"][0]["why"] and view["level"] == "act"
    raw["host_drive"]["free_bytes"] = 5 * GB                                     # under the disk guard's 20 GB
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


def test_t2972_utc_day_store_spans_one_ist_date_more_without_a_false_check():
    """T-2972 (16 Nov 01:11 IST survey): the Operations log, pruned by whole UTC days with a 7-day rule, read as IST
    dates 8..16 Nov = 9 dates: a correct prune, not a clean-up that "may not be running". One more date is a check."""
    rule = {"text": "events older than 7 days are archived", "setting": "logging.yaml retention.operations_events_days",
            "value": 7, "forever": False, "unit": "days", "day_basis": "utc"}
    raw = body()
    raw["survey"]["stores"] = [store("opslog", first_day="2026-11-08", last_day="2026-11-16", span_days=9, retention=rule),
                               store("over", first_day="2026-11-07", last_day="2026-11-16", span_days=10, retention=rule),
                               store("istday", span_days=9, retention={**rule, "day_basis": "ist"})]
    rows = {s["id"]: s for s in sv.build_view(raw, NOW)["stores"]}
    assert rows["opslog"]["level"] == "ok", rows["opslog"]["why"]
    assert "holds 10 days but its rule keeps 7" in rows["over"]["why"]
    assert "holds 9 days but its rule keeps 7" in rows["istday"]["why"]


def _nov17_body(*stores: dict) -> dict:
    raw = body()
    raw["survey"] = {**raw["survey"], "measured_at": "2026-11-16T22:16:45+00:00", "day": "2026-11-17", "stores": list(stores)}
    return raw


NOV17 = datetime(2026, 11, 17, 3, 15, tzinfo=timezone.utc)   # 08:45 IST, five hours after the survey
SESSIONS_5 = {"text": "the last 5 trading days stay here", "setting": "INSIGHT_SNAPSHOT_DAYS", "value": 5,
              "forever": False, "unit": "trading days"}


def test_t3809_trading_day_stores_are_counted_in_sessions_not_calendar_days():
    """System page 17 Nov 2026: "Option chain snapshots 9 days held, kept 5" and "Raw market capture 5 days, kept 3"
    read as stores past their limit; they held exactly their sessions before today (8 Nov was the Muhurat session)
    plus today. Old code: no session count, the calendar span on the card. One session more is a check."""
    rows = {s["id"]: s for s in sv.build_view(_nov17_body(
        store("option-chain", first_day="2026-11-08", last_day="2026-11-16", span_days=9, retention=SESSIONS_5),
        store("raw", first_day="2026-11-12", last_day="2026-11-16", span_days=5, days_with_data=3,
              dated_days=["2026-11-12", "2026-11-13", "2026-11-16"], retention={**SESSIONS_5, "value": 3}),
        store("over", first_day="2026-11-06", last_day="2026-11-16", span_days=11, retention=SESSIONS_5),
    ), NOV17)["stores"]}
    assert (rows["option-chain"]["held_text"], rows["option-chain"]["kept_text"]) == ("6 sessions", "5 sessions + today")
    assert rows["option-chain"]["level"] == "ok" and rows["raw"]["level"] == "ok"
    assert (rows["raw"]["held_text"], rows["raw"]["kept_text"]) == ("3 sessions", "3 sessions + today")
    assert rows["over"]["level"] == "check" and "holds 7 sessions; its rule keeps 5 before today plus today" in rows["over"]["why"]


def test_t3789_a_day_on_its_way_out_is_said_and_not_flagged():
    """System page 19 Nov 2026: "Raw market capture holds 5 sessions; its rule keeps 3 before today plus today: the
    clean-up may not be running" while the clean-up ran daily: an older raw day is reduced first and its originals go
    at the next run, once the reduced copy is verified on the external drive, so one session more is the rule itself
    (the catalogue's pending_sessions). Old code: check. A second session over is still a check."""
    days = ["2026-11-12", "2026-11-13", "2026-11-16", "2026-11-17", "2026-11-18"]
    two_step = {**SESSIONS_5, "value": 3, "pending_sessions": 1, "pending_why": "its originals go at the next clean-up"}
    rows = {s["id"]: s for s in sv.build_view(_nov17_body(
        store("raw", first_day=days[0], last_day=days[-1], span_days=7, days_with_data=5, dated_days=days, retention=two_step),
        store("plain", first_day=days[0], last_day=days[-1], span_days=7, days_with_data=5, dated_days=days,
              retention={**SESSIONS_5, "value": 3}),
        store("late", first_day="2026-11-11", last_day=days[-1], span_days=8, days_with_data=6,
              dated_days=["2026-11-11", *days], retention=two_step),
    ), NOV17)["stores"]}
    assert rows["raw"]["level"] == "ok"
    assert rows["raw"]["why"] == ("holds 5 sessions: 3 before today plus today, and 1 older on the way out "
                                  "(its originals go at the next clean-up)")
    assert rows["plain"]["level"] == "check" and "the clean-up may not be running" in rows["plain"]["why"]
    assert rows["late"]["level"] == "check"
    assert "holds 6 sessions; its rule keeps 3 before today plus today and 1 on the way out" in rows["late"]["why"]
    # the catalogue says it for the raw capture, and the survey passes it on
    from data_backup import storage_survey
    spec = next(s for s in json.loads(sv.CATALOGUE.read_text(encoding="utf-8"))["stores"] if s["id"] == "raw-capture")
    passed = storage_survey.retention(spec["retention"], None)
    assert passed["pending_sessions"] == 1 and "verified on the external drive" in passed["pending_why"]
    assert "pending_sessions" not in storage_survey.retention({"kept": "forever"}, None)


def test_t3809_a_kept_day_says_why_it_waits_and_a_clean_up_is_aged_at_the_survey():
    """Live ticks 17 Nov: "failed for 2026-10-17, 2026-10-18, 2026-10-20" while the clean-up kept three off-session
    days until their archive reaches the external drive; Operations log "the last clean-up was 5 h ago" for an hourly
    clean-up read 9 min before the survey. Old code: "failed", and the age at serve time."""
    # the collector's real words (review S7: the day has no archive on D: yet; the after-close Kite archive job builds it)
    kept = [{"day": d, "error": f"kept: not a session ({w} {d}): ticks recorded off-session, kept until the nightly archive copies the day to E: (no archive of date={d} on D: "}
            for d, w in (("2026-10-17", "Sat"), ("2026-10-18", "Sun"))]
    ticks = store("live-ticks", first_day="2026-10-17", last_day="2026-11-16", span_days=31, days_with_data=8,
                  dated_days=["2026-10-17", "2026-10-18", "2026-11-09", "2026-11-11", "2026-11-12", "2026-11-13", "2026-11-16", "2026-11-08"],
                  retention=SESSIONS_5,
                  cleanup={"state": "failed", "at": "2026-11-16T13:51:31+00:00", "expected_hours": 36, "removed": 0, "failed": kept})
    ops = store("ops", first_day="2026-11-09", last_day="2026-11-17", span_days=9,
                retention={"text": "7 days", "setting": "logging.yaml", "value": 7, "forever": False, "unit": "days", "day_basis": "utc"},
                cleanup={"state": "ok", "at": "2026-11-16T22:07:45+00:00", "expected_hours": 3, "removed": 0, "failed": []})
    rows = {s["id"]: s for s in sv.build_view(_nov17_body(ticks, ops), NOV17)["stores"]}
    t = rows["live-ticks"]
    assert t["held_text"] == "6 sessions + 2 other days" and t["level"] == "check"
    assert "failed" not in t["why"] and "kept 2026-10-17: not a session (Sat 2026-10-17)" in t["why"]
    assert "kept 2026-10-17, 2026-10-18, waiting for their archive on D: (the after-close Kite archive job builds it)" in t["why"]
    # review S6: a real data fault (the archive holds fewer rows than the live store) keeps its failed words
    fault = {**ticks, "id": "fault", "cleanup": {**ticks["cleanup"], "failed": [
        {"day": "2026-11-06", "error": "kept: the archive of date=2026-11-06 holds 10 ticks rows, the live store 12"}]}}
    row = {s["id"]: s for s in sv.build_view(_nov17_body(fault), NOV17)["stores"]}["fault"]
    assert "failed for 2026-11-06" in row["why"] and "holds 10 ticks rows, the live store 12" in row["why"]
    assert "waiting for" not in row["why"]
    assert rows["ops"]["level"] == "ok", rows["ops"]["why"]
    assert rows["ops"]["kept_text"] == "7 days + today (UTC days)"


def test_t3809_an_empty_by_design_store_and_a_file_over_its_cap_say_so():
    """"Raw capture spool: days unknown" (a missing check) for a spool that is empty between sessions; "history cache
    288 MB, kept up to 256 MB" without a word on why. Old code: check "not found", and no reason."""
    spool = store("raw-spool", bytes=0, files=0, first_day=None, last_day=None, span_days=None, days_with_data=0,
                  reason="empty between sessions: after the close each day's packets become the raw Parquet day",
                  empty_by_design=True)
    cache = store("history-days-cache", **{**HISTORY_CACHE, "bytes": 288 * 2 ** 20})
    rows = {s["id"]: s for s in sv.build_view(_nov17_body(spool, cache), NOV17)["stores"]}
    assert (rows["raw-spool"]["level"], rows["raw-spool"]["held_text"]) == ("ok", "empty")
    assert "empty between sessions" in rows["raw-spool"]["why"]
    assert rows["history-days-cache"]["level"] == "ok"
    assert "the 256 MB cap counts the cached candles inside it" in rows["history-days-cache"]["why"]
    # review S6: empty by design only off-session; a file far over its cap (1.5x) is a check
    body = _nov17_body(spool, store("history-days-cache", **{**HISTORY_CACHE, "bytes": 400 * 2 ** 20}))
    body["survey"]["measured_at"] = "2026-11-17T05:00:00+00:00"   # 10:30 IST, in session
    rows = {s["id"]: s for s in sv.build_view(body, NOV17)["stores"]}
    assert rows["raw-spool"]["level"] == "check" and "empty during the session" in rows["raw-spool"]["why"]
    assert rows["history-days-cache"]["level"] == "check" and "over 1.5 times its 256 MB cap" in rows["history-days-cache"]["why"]


def test_review_s5_a_day_the_schedule_cannot_vouch_for_counts_as_a_possible_session(monkeypatch):
    class Unverified:
        def is_trading_day(self, day):
            return None
    monkeypatch.setattr(sv.shared.session, "may_be_session", lambda day, closed=None, schedule=None: day.weekday() < 5)
    raw = {"first_day": "2026-11-16", "last_day": "2026-11-17", "dated_days": ["2026-11-14", "2026-11-16", "2026-11-17"]}
    assert sv.sessions_held(raw, Unverified()) == 2   # old code: 0 (an unverified day counted as no session)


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
    got = TestClient(app).get("/api/ideas/operations/storage").json()
    assert got["schema"] == "mm.storage_view.v1" and got["level"] == "check" and got["problems"]


def test_storage_view_thresholds_come_from_the_catalogue():
    th = sv.thresholds()
    assert th["headroom_act_days"] == 14 and th["safety_window_ist"] == ["10:00", "16:00"]
    assert th["after_close_due"] == "FO.close+150m" and "after_close_old_hours" not in th   # T-2597: retired


# The web's mocked body (core/web/tests/fixtures/t1516-storage-view.json, used by the Vitest model test and the Playwright
# spec) is THIS service's answer for a fixed body and clock, so the UI is never tested on a shape the service cannot
# send. Regenerate with T1516_WRITE_FIXTURE=1 after a deliberate change of the view.
WEB_FIXTURE = sv.CATALOGUE.parents[1] / "web" / "tests" / "fixtures" / "t1516-storage-view.json"


HISTORY_CACHE = dict(name="Market-data history cache", volumes=["insight-data-state"], bytes=67 * 2 ** 20, files=1,
                     first_day=None, last_day=None, span_days=None, dates_from="no dates are read from this store",
                     retention={"text": "the least recently used day pieces are removed above 256 MB",
                                "setting": "INSIGHT_HISTORY_DAYS_MAX_MB (container setting, code default 256)",
                                "value": 256, "forever": False, "unit": "MB"},
                     snapshot={"excluded": True, "why": "T-1558: a cache refetched from Kite on demand",
                               "shown": "Not in the nightly backup: it can be fetched again from Kite"})


def test_t1558_a_store_left_out_of_the_nightly_snapshot_says_so():
    """T-1558 (live check 1 Nov 2026): the storage answer had no excluded flag for the history cache. The row carries
    the survey's snapshot rule (from the store registry); an older survey without it is 'not known', never 'backed up'."""
    view = sv.build_view(body(survey={"measured_at": "2026-10-23T16:00:00+00:00", "day": "2026-10-23", "volumes": {},
                                      "stores": [store("history-days-cache", **HISTORY_CACHE), store("tapes"),
                                                 store("decisions", snapshot={"excluded": False, "why": None, "shown": None})]}),
                         NOW, th=sv.thresholds())
    rows = {s["id"]: s for s in view["stores"]}
    cache = rows["history-days-cache"]
    assert (cache["in_nightly_snapshot"], cache["snapshot_note"]) == (False, "Not in the nightly backup: it can be fetched again from Kite")
    assert cache["snapshot_why"].startswith("T-1558") and cache["level"] == "ok"
    assert (rows["decisions"]["in_nightly_snapshot"], rows["decisions"]["snapshot_note"]) == (True, None)
    # T-2627: the cache's 256 is a size cap in MB, never "kept 256 days"; a rule in days stays days
    assert (cache["kept_days"], cache["kept_limit"]) == (None, "256 MB")
    assert (rows["tapes"]["in_nightly_snapshot"], rows["tapes"]["snapshot_note"]) == (None, None)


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
              last_day="2026-10-22", span_days=3654, snapshot={"excluded": False, "why": None, "shown": None}),
        store("history-days-cache", **HISTORY_CACHE),   # T-1558: left out of the nightly snapshot
    ]
    raw["history"] = [{"day": "2026-10-20", "stores": {"tapes": 160 * 2 ** 20, "decisions": 80 * 2 ** 20}},
                      {"day": "2026-10-23", "stores": {"tapes": 175 * 2 ** 20, "decisions": 90 * 2 ** 20}}]
    raw["disk_files"] = disk_files()   # T-3086: the disk file measured, no compact has succeeded yet
    return raw


def test_storage_view_web_fixture_is_the_service_answer():
    view = sv.build_view(fixture_body(), NOW, th=sv.thresholds())
    text = json.dumps(view, indent=1, sort_keys=True) + "\n"
    if os.getenv("T1516_WRITE_FIXTURE") == "1":
        WEB_FIXTURE.write_text(text, encoding="utf-8", newline="\n")
    assert WEB_FIXTURE.read_text(encoding="utf-8") == text
    assert view["level"] == "act" and view["backups"][0]["id"] == "nightly" and view["stores"][0]["id"] == "news"


# ── T-3086: Docker's disk file against its data, and the weekly compact ─────────────────────────────────────────────
def disk_files(measured_at="2026-10-23T07:51:36+05:30", last_ok_at=None,
               last_attempt="Refused: 8 container(s) still run.") -> dict:
    return {"files": [{"id": "docker", "name": "Docker disk file", "state": "ok", "measured_at": measured_at,
                       "file_gb": 74.16, "data_gb": 56.98, "slack_gb": 17.18, "build_cache_gb": 14.77, "images_gb": 12.05,
                       "volumes_gb": 30.16}],
            "compact": {"last_ok_at": last_ok_at, "last_attempt_at": "2026-10-23T05:30:00+00:00", "last_attempt": last_attempt,
                        "every_days": 7, "day": "Saturday", "time_ist": "10:00", "retry_minutes": 60}}


def test_t3086_disk_file_against_its_data_and_a_compact_never_done_is_check():
    view = sv.build_view(body(disk_files=disk_files()), NOW)
    file_row, compact = view["disk_files"]
    assert (file_row["id"], file_row["level"], file_row["file_gb"], file_row["data_gb"], file_row["slack_gb"]) == \
        ("docker_file", "ok", 74.16, 56.98, 17.18)
    assert file_row["why"].startswith("74.2 GB on the drive for 57.0 GB of data; 17.2 GB a compact gives back (23 Oct 07:51)")
    assert compact["level"] == "check" and "no compact has succeeded yet (every 7 days from Saturday 10:00 IST)" in compact["why"]
    assert "last try 23 Oct 11:00: Refused: 8 container(s) still run." in compact["why"]
    assert view["level"] == "check" and "Disk file compact: no compact has succeeded yet" in view["headline"]
    # T-3809 (17 Nov: "Never" and nothing else): the owner's one step to run it is said on the row
    assert "it runs by itself when the stack rests on a day off" in compact["why"]
    assert "scripts\\mm.ps1 rest, then in a PowerShell opened as administrator" in compact["why"]
    assert "deploy\\docker\\Compact-Disks.ps1, then scripts\\mm.ps1 start" in compact["why"]


def test_t3086_recent_compact_is_ok_old_one_and_old_measurement_are_check():
    fresh = sv.build_view(body(disk_files=disk_files(last_ok_at="2026-10-17T05:00:00+00:00")), NOW)
    assert [r["level"] for r in fresh["disk_files"]] == ["ok", "ok"] and fresh["level"] == "ok"
    assert fresh["disk_files"][1]["why"] == "last compact 17 Oct 10:30; runs every 7 days from Saturday 10:00 IST"
    old = sv.build_view(body(disk_files=disk_files(measured_at="2026-10-21T07:51:36+05:30",
                                                   last_ok_at="2026-10-15T05:00:00+00:00")), NOW)
    file_row, compact = old["disk_files"]
    assert file_row["level"] == "check" and "(63 h old, 21 Oct 07:51)" in file_row["why"]
    assert compact["level"] == "check" and compact["why"].startswith("the last compact was 8 days ago (15 Oct 10:30)")


def test_t3086_not_measured_is_check_and_an_older_storage_file_shows_nothing():
    raw = disk_files()
    raw["files"][0].update(state="none", measured_at=None, file_gb=None, data_gb=None, slack_gb=None)
    view = sv.build_view(body(disk_files=raw), NOW)
    assert view["disk_files"][0]["level"] == "check" and view["disk_files"][0]["why"].startswith("not measured yet")
    assert sv.build_view(body(), NOW)["disk_files"] == []


# ── T-3340: the WSL Ubuntu disk file (ext4.vhdx) beside Docker's, every line under 100 characters ──────────────────
def test_t3340_wsl_disk_file_shows_size_data_and_reclaimable_gap_in_short_lines():
    raw = disk_files()
    raw["files"].append({"id": "wsl", "name": "WSL Ubuntu disk file", "state": "ok", "measured_at": "2026-10-23T07:51:36+05:30",
                         "file_gb": 72.04, "data_gb": 16.31, "slack_gb": 55.73})
    view = sv.build_view(body(disk_files=raw), NOW)
    wsl = next(r for r in view["disk_files"] if r["id"] == "wsl_file")
    # T-3889: 55.7 GB held over its data is a check that names the gap and its one step
    assert (wsl["name"], wsl["level"], wsl["file_gb"], wsl["data_gb"], wsl["slack_gb"]) == \
        ("WSL Ubuntu disk file", "check", 72.04, 16.31, 55.73)
    assert wsl["why"] == "56 GB can be given back by the compaction: it needs the stack at rest (23 Oct 07:51)"
    old = sv.build_view(body(disk_files=disk_files(measured_at="2026-10-11T07:51:36+05:30")), NOW)
    for row in (r for r in view["disk_files"] + old["disk_files"] if r["id"].endswith("_file")):
        assert len(row["why"]) < 100, row["why"]


# ── T-3889: the data drive's own free space (D:), never the VM's virtual disk; its consumers and the compaction's gap ─
def t3889_body(**host) -> dict:
    """17 Nov 2026 in figures: D: 109 GB free; the survey container sees the VM's disk (951.7 GB free); Docker's file
    106.8 GB for 62.6 GB, WSL's 56.2 GB for 21.0 GB; local-data's folders grew 1.68 GB a day."""
    files = {"files": [
        {"id": "docker", "name": "Docker disk file", "state": "ok", "measured_at": "2026-10-23T11:14:00+05:30",
         "file_gb": 106.8, "data_gb": 62.6, "slack_gb": 44.2},
        {"id": "wsl", "name": "WSL Ubuntu disk file", "state": "ok", "measured_at": "2026-10-23T11:14:00+05:30",
         "file_gb": 56.2, "data_gb": 21.0, "slack_gb": 35.2}],
        "compact": {"last_ok_at": "2026-10-17T05:00:00+00:00", "every_days": 7}}
    raw = body(disk_files=files)
    raw["survey"]["disk"] = {"free_bytes": int(951.7 * GB), "total_bytes": 1000 * GB}
    raw["history"] = []
    raw["host_drive"] = {"drive": "D:", "free_bytes": 109 * GB, "total_bytes": 476 * GB, "measured_at": NOW.isoformat(),
                         "folders": {"server-state": 9_000_000_000, "watchdog": 200_000_000, "ai": 3_500_000_000},
                         "folders_day": "2026-10-23", "folders_growth_bytes_per_day": int(1.68 * GB),
                         "folders_trend_days": 7, **host}
    return raw


def test_t3889_drive_row_is_the_host_drive_not_the_vm_disk():
    view = sv.build_view(t3889_body(), NOW)
    drive = next(d for d in view["disks"] if d["id"] == "drive")
    assert (drive["name"], drive["free_bytes"], drive["total_bytes"]) == ("Data drive D:", 109 * GB, 476 * GB)
    assert drive["why"].startswith("109.0 GB free")
    assert drive["why"].endswith("; 79 GB can be given back by the compaction: it needs the stack at rest")
    assert drive["slack_gb"] == 79.4 and drive["measured_at"] == NOW.isoformat()
    # the trend: the folders' measured 1.68 GB a day (no store has a measured growth here): about 65 days left
    assert drive["growth_bytes_per_day"] == int(1.68 * GB) and drive["headroom_days"] == round(109 * GB / int(1.68 * GB), 1)
    assert "local-data's folders over the last 7 days" in drive["basis"]
    assert all("951" not in r["why"] for r in view["disks"]) and "951" not in view["headline"]


def test_t3889_drive_consumers_are_named_biggest_first():
    drive = next(d for d in sv.build_view(t3889_body(), NOW)["disks"] if d["id"] == "drive")
    assert [(c["name"], c["gb"]) for c in drive["consumers"]] == [
        ("Docker disk file", 106.8), ("WSL Ubuntu disk file", 56.2), ("server-state folder", 9.0), ("ai folder", 3.5),
        ("watchdog folder", 0.2)]
    many = {f"f{i}": (i + 1) * 10**9 for i in range(10)}
    names = [c["name"] for c in sv.drive_consumers({"folders": many, "folders_day": "2026-10-23"}, None, shown=4)]
    assert names == ["f9 folder", "f8 folder", "f7 folder", "7 other folders"]
    assert sv.drive_consumers(None, None) == []


def test_t3889_disk_file_slack_warns_with_the_one_step():
    rows = {r["id"]: r for r in sv.build_view(t3889_body(), NOW)["disk_files"]}
    assert rows["docker_file"]["level"] == "check"
    assert rows["docker_file"]["why"] == "44 GB can be given back by the compaction: it needs the stack at rest (23 Oct 11:14)"
    assert rows["wsl_file"]["level"] == "check" and rows["wsl_file"]["why"].startswith("35 GB can be given back")


def test_t3889_older_storage_file_reads_the_backup_copies_free_space_labelled():
    raw = t3889_body()
    del raw["host_drive"]
    drive = next(d for d in sv.build_view(raw, NOW)["disks"] if d["id"] == "drive")
    assert drive["free_bytes"] == 300 * GB and drive["name"] == "Data drive" and drive["measured_at"] is None
    assert "the watchdog has not written the drive's own reading yet" in drive["basis"]
    assert "trend not measured yet" in drive["basis"]
    raw["backup_disk"] = None
    drive = next(d for d in sv.build_view(raw, NOW)["disks"] if d["id"] == "drive")
    assert drive["level"] == "check" and drive["why"] == "free space unknown"


def test_t3789_a_waiting_safety_copy_is_a_check_with_its_last_good_time_never_a_failure():
    # 19 Nov 2026 11:20 IST: the 11:00 copy waited for a database in use; the 10:00 copy was good. Old view: "Failed".
    raw = body()
    raw["backups"]["safety"] = {"state": "waiting", "at": "2026-11-19T05:30:02Z", "ok": False, "last_ok_at": "2026-11-19T04:30:02Z",
                                "detail": "waiting, not failed: aiad-state/news.sqlite3 was in use by a service"}
    raw["backups"]["after_close"] = {"state": "ok", "at": "2026-11-18T10:40:02Z", "ok": True, "last_ok_at": "2026-11-18T10:40:02Z"}
    raw["backups"]["nightly"] = {"state": "ok", "at": "2026-11-18T23:00:02Z", "ok": True, "last_ok_at": "2026-11-18T23:00:02Z"}
    raw["backups"]["external"] = {"state": "ok", "at": "2026-11-19T01:22:27Z", "detail": "copied"}
    at = datetime(2026, 11, 19, 5, 50, tzinfo=timezone.utc)   # 11:20 IST, Thursday
    safety = next(b for b in sv.build_view(raw, at)["backups"] if b["id"] == "safety")
    assert (safety["level"], safety["word"]) == ("check", "Waiting")
    assert "last good copy 19 Nov 10:00" in safety["why"] and "in use by a service" in safety["why"]
    # two hours without a good copy is act now (it keeps waiting, so the last good one gets old)
    later = datetime(2026, 11, 19, 7, 5, tzinfo=timezone.utc)   # 12:35 IST: 2.5 h after the 10:00 copy
    old = next(b for b in sv.build_view(raw, later)["backups"] if b["id"] == "safety")
    assert (old["level"], old["word"]) == ("act", "Old")

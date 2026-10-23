"""T-1551 tick spool retention on System > Storage: the store row shows the last clean-up time from the owner's record
(the live-signals engine's spool/cleanup.json, read by the survey), and a clean-up that never ran, failed or is older
than its expected hours is 'check' with the reason, even while the store's day count still looks within the rule."""
from __future__ import annotations

from datetime import datetime, timezone

from orchestrator import storage_view as sv

NOW = datetime(2026, 10, 24, 6, 0, tzinfo=timezone.utc)          # 11:30 IST
TODAY = "2026-10-24"


def spool(cleanup=None, span=4):
    raw = {"id": "tick-spool", "name": "Tick spool", "state": "ok", "bytes": 1, "files": 1, "first_day": "2026-10-21",
           "last_day": TODAY, "span_days": span,
           "retention": {"text": "days older than 3 days are removed", "setting": "signal_engine.yaml data.spool_keep_days",
                         "value": 3, "forever": False}}
    if cleanup is not None:
        raw["cleanup"] = cleanup
    return raw


def rec(**kw):
    return {"state": "ok", "at": "2026-10-23T10:40:00+00:00", "expected_hours": 36, "removed": 3, "compacted_late": 2,
            "failed": [], "kept_uncompacted": [], "by": "the live-signals engine", **kw}


def test_tick_spool_retention_view_shows_the_last_clean_up_time():
    row = sv._store_row(spool(rec()), [], TODAY, NOW)
    assert row["level"] == "ok"
    assert row["last_cleanup"]["at"] == "2026-10-23T10:40:00+00:00"
    assert row["last_cleanup"]["text"] == "23 Oct 16:10: 3 day(s) removed, 2 late day(s) turned into bars first"


def test_tick_spool_retention_view_old_never_or_failed_clean_up_is_check():
    old = sv._store_row(spool(rec(at="2026-10-21T10:40:00+00:00")), [], TODAY, NOW)
    assert old["level"] == "check" and old["why"].startswith("the last clean-up was 67 h ago (21 Oct 16:10)")
    never = sv._store_row(spool({"state": "none", "at": None, "expected_hours": 36}), [], TODAY, NOW)
    assert never["level"] == "check" and never["why"] == "no clean-up has been recorded"
    assert never["last_cleanup"]["text"] == "never recorded"
    failed = sv._store_row(spool(rec(state="failed", failed=[{"day": "2026-10-20", "error": "RuntimeError: x"}])), [], TODAY, NOW)
    assert failed["level"] == "check" and "failed for 2026-10-20" in failed["why"]
    over = sv._store_row(spool(rec(at="2026-10-16T10:40:00+00:00"), span=7), [], TODAY, NOW)
    assert over["why"].startswith("holds 7 days but its rule keeps 3") and "the last clean-up was" in over["why"]


def test_tick_spool_retention_store_without_a_record_is_unchanged():
    row = sv._store_row(spool(), [], TODAY, NOW)
    assert row["last_cleanup"] is None and row["level"] == "ok"

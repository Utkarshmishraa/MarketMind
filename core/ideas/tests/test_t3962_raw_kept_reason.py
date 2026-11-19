"""T-3962 (System > Storage 19 Nov 2026: "Raw market capture holds 6 sessions; its rule keeps 3 before today plus today: the
clean-up may not be running" while the jobs chain's raw_retention ran every session and kept the old days on purpose, each
with its reason in raw/retention.json ``kept``): the survey carries those reasons and the row says them. Old code: the record's
``kept`` was dropped, so the page blamed a clean-up that had run. Fixed clock, fixture records; no Docker."""
from __future__ import annotations

import json

from data_backup import storage_survey
from ideas import storage_view as sv
from ideas.tests.test_t1516_storage_view import store
from ideas.tests.test_t1516_storage_view import SESSIONS_5, NOV17, _nov17_body

DAYS = ["2026-11-12", "2026-11-13", "2026-11-16", "2026-11-17", "2026-11-18"]
RAW_RULE = {**SESSIONS_5, "value": 3, "pending_sessions": 1, "pending_why": "its originals go at the next clean-up"}
KEPT = {"2026-11-12": "originals kept: the reduced copy of 2026-11-12 is not recorded as verified on the external drive yet",
        "2026-11-13": "kept whole: the day's positions could not be read"}


def raw_store(**cleanup):
    return store("raw", first_day=DAYS[0], last_day=DAYS[-1], span_days=7, days_with_data=5, dated_days=DAYS, retention=RAW_RULE,
                 cleanup={"state": "ok", "at": "2026-11-16T12:23:01+00:00", "expected_hours": 96, "removed": 0, "failed": [],
                          "kept_uncompacted": [], **cleanup})


def test_the_survey_passes_the_kept_days_and_their_reasons_on(tmp_path):
    folder = tmp_path / "replay-data" / "market_minds" / "raw"
    folder.mkdir(parents=True)
    (folder / "retention.json").write_text(json.dumps({"ok": True, "at": "2026-11-16T12:23:01+00:00", "removed": [], "kept": KEPT}),
                                           encoding="utf-8")
    record = storage_survey.last_cleanup({"file": "market_minds/raw/retention.json", "expected_hours": 96}, tmp_path, ["replay-data"])
    assert record["state"] == "ok" and record["kept"] == [{"day": d, "reason": r} for d, r in sorted(KEPT.items())]
    (folder / "retention.json").write_text(json.dumps({"ok": True, "at": "x", "removed": []}), encoding="utf-8")
    assert storage_survey.last_cleanup({"file": "market_minds/raw/retention.json"}, tmp_path, ["replay-data"])["kept"] == []


def test_a_clean_up_that_kept_old_days_on_purpose_is_said_with_its_reason_not_blamed():
    kept = [{"day": d, "reason": r} for d, r in sorted(KEPT.items())]
    [row] = sv.build_view(_nov17_body(raw_store(kept=kept)), NOV17)["stores"]
    assert row["level"] == "check" and "the clean-up may not be running" not in row["why"]
    assert ("the last clean-up kept 2026-11-12: originals kept: the reduced copy of 2026-11-12 is not recorded as verified"
            in row["why"])
    assert row["last_cleanup"]["kept"] == kept


def test_without_a_clean_up_record_the_old_words_stay():
    [row] = sv.build_view(_nov17_body(store("plain", first_day=DAYS[0], last_day=DAYS[-1], span_days=7, days_with_data=5,
                                            dated_days=DAYS, retention={**SESSIONS_5, "value": 3})), NOV17)["stores"]
    assert "the clean-up may not be running" in row["why"]

"""T-2585: a fresh clone's local copy gets one finished SIMULATED Test-a-day run, read by the same read side the Desk
uses (day_runs), every piece labelled; a run that exists is never replaced. Temp folders only; no Kite, no network.

Old code: no sample existed (backtest.sandbox.sample_run missing), so the local copy's Desk TEST lane was empty."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

from backtest.sandbox import day_runs, sample_run

NOW = datetime(2026, 11, 1, 6, 0, tzinfo=timezone.utc)


def test_the_sample_run_is_finished_labelled_and_read_by_the_desk_read_side(tmp_path):
    req, runs = tmp_path / "requests", tmp_path / "runs"
    made = sample_run.seed(req, runs, NOW)
    assert made["run_id"] == sample_run.RUN_ID and made["inbox_rows"] == 2
    listed = day_runs.all_runs(req, runs)
    assert len(listed) == 1 and listed[0]["state"] == day_runs.DONE and listed[0]["label"] == day_runs.LABEL
    assert listed[0]["window"]["start"].startswith(sample_run.SESSION)
    summary = day_runs.summary(sample_run.RUN_ID, runs)
    assert summary["label"].startswith("SIMULATED") and summary["alerts"] == 2
    report = day_runs.report(sample_run.RUN_ID, runs)
    assert report["test"] is True and report["simulated"] is True and report["sample"] is True
    # the Desk TEST slider at 11:30 IST of the sample day: both ideas received, each row labelled
    desk = day_runs.desk_at(sample_run.RUN_ID, datetime.fromisoformat(f"{sample_run.SESSION}T11:30:00+05:30"), runs)
    assert desk["test"] is True and desk["label"] == day_runs.LABEL and len(desk["items"]) == 2
    for item in desk["items"]:
        assert item["title"].endswith("(SIMULATED)") and item["test"] is True
        assert item["payload"]["simulated"] is True and item["payload"]["sample"] is True
    early = day_runs.desk_at(sample_run.RUN_ID, datetime.fromisoformat(f"{sample_run.SESSION}T09:30:00+05:30"), runs)
    assert early["items"] == []          # nothing before its simulated time


def test_an_existing_request_is_never_replaced(tmp_path):
    req, runs = tmp_path / "requests", tmp_path / "runs"
    req.mkdir()
    (req / "2026-10-22_20261022T120000Z.json").write_text(json.dumps({"run_id": "2026-10-22_20261022T120000Z"}))
    assert sample_run.seed(req, runs, NOW) is None
    assert not runs.exists()
    assert sample_run.seed(tmp_path / "r2", tmp_path / "j2", NOW) is not None
    assert sample_run.seed(tmp_path / "r2", tmp_path / "j2", NOW + timedelta(days=1)) is None   # second start: kept

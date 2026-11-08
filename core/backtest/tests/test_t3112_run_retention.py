"""T-3112 / T-3124 (owner rule 6 Nov 2026: data on D: is deleted only once a verified copy is on the external drive):
the Test a day and Test a setup run folders shrink only behind Mirror-Archive.ps1's verified receipt, and never the runs
the pages list.

SIMULATED fixtures only (tmp folders, a fixed clock, a receipt written as Mirror-Archive.ps1 writes it). Fails on the old
code: there was no retention at all (backtest.sandbox.run_retention did not exist, and no chain job ran one), so every
run kept its 249 MB sandbox store for ever."""
from __future__ import annotations

import gzip
import json
from datetime import datetime, timedelta, timezone

import pytest

from backtest import setup_runs
from backtest.sandbox import day_runs, run_retention as rr
from jobs.jobs import load_settings
from shared.contracts import archive_copy

NOW = datetime(2026, 11, 8, 18, 0, tzinfo=timezone.utc)
DAYS = ["2026-11-06", "2026-11-05", "2026-11-04", "2026-11-03", "2026-11-02", "2026-10-30", "2026-10-29"]


def make_run(runs, day, stamp="20261107T000000Z", state=day_runs.DONE):
    run_id = f"{day}_{stamp}"
    d = runs / run_id
    (d / "sandbox").mkdir(parents=True)
    (d / "report_work").mkdir()
    (d / "request.json").write_text(json.dumps({"run_id": run_id, "session": day, "requested_at": NOW.isoformat(),
                                                "scheduled": True}))
    (d / "status.json").write_text(json.dumps({"run_id": run_id, "session": day, "state": state}))
    (d / "manifest.json").write_text(json.dumps({"window": {"start": f"{day}T03:45:00Z", "end": f"{day}T10:00:00Z"}}))
    (d / "report.json").write_text(json.dumps({"label": day_runs.LABEL, "sim": {"alerts": [1]}}))
    (d / "REPORT.md").write_text("# report")
    (d / day_runs.SANDBOX_DB).write_bytes(b"sandbox store " * 1000)
    (d / "report_work" / "live_work.sqlite3").write_bytes(b"work" * 100)
    return d


def mirror(pkg, target="E:\\MarketMind-archive"):
    """The receipt Mirror-Archive.ps1 writes after every file verified on D: and on the external drive."""
    (pkg / archive_copy.RECEIPT).write_text(json.dumps({
        "schema": archive_copy.RECEIPT_SCHEMA, "day": pkg.name, "verified": True, "target": f"{target}\\{pkg.name}",
        "manifest_sha256": archive_copy.sha256_file(pkg / "manifest.json"), "at": NOW.isoformat()}))


@pytest.fixture()
def place(tmp_path):
    runs, outbox = tmp_path / "test-day", tmp_path / "outbox"
    runs.mkdir()
    outbox.mkdir()
    return runs, outbox


def night(runs, outbox, days=DAYS, setup=None, now=NOW):
    return rr.night(now, runs=runs, requests=runs.parent / "no-spool", setup_runs_dir=setup or runs.parent / "no-setup",
                    outbox=outbox, days=days)


def test_the_chain_runs_retention_after_test_a_day_and_before_the_summary():
    jobs = load_settings().jobs
    names = [j.name for j in jobs]
    job = next(j for j in jobs if j.name == "run_retention")
    assert names.index("test_day_run") < names.index("run_retention") < names.index("chain_summary")
    assert job.module == "backtest.sandbox.run_retention" and list(job.args) == ["night"]


def test_an_old_run_without_a_receipt_is_only_packed_and_stays_whole(place):
    runs, outbox = place
    old = make_run(runs, "2026-10-29", "20261029T120000Z")
    newer = make_run(runs, "2026-10-29", "20261030T120000Z")       # the day's newest run: the listed one
    before = rr.run_files(old)
    rows = night(runs, outbox)["test_day"]
    assert {r["run_id"]: r["action"] for r in rows}[old.name] == "packed"
    assert rr.run_files(old).keys() == before.keys()                # nothing removed without the external copy
    pkg = rr.package_dir(outbox, rr.TEST_DAY, old.name)
    manifest = json.loads((pkg / "manifest.json").read_text())
    entry = next(e for e in manifest["files"] if e["path"] == day_runs.SANDBOX_DB)
    assert gzip.decompress((pkg / entry["file"]).read_bytes()) == (old / day_runs.SANDBOX_DB).read_bytes()
    assert entry["raw_sha256"] == archive_copy.sha256_file(old / day_runs.SANDBOX_DB)
    again = {r["run_id"]: r for r in night(runs, outbox)["test_day"]}[old.name]   # next night, still no receipt
    assert again["action"] == "waiting" and "no verified external-drive copy" in again["reason"]
    assert (old / day_runs.SANDBOX_DB).is_file() and (newer / day_runs.SANDBOX_DB).is_file()


def test_an_unlisted_run_with_a_verified_receipt_keeps_only_its_status_and_the_d_package_goes(place):
    runs, outbox = place
    old = make_run(runs, "2026-10-29", "20261029T120000Z")
    make_run(runs, "2026-10-29", "20261030T120000Z")
    night(runs, outbox)
    pkg = rr.package_dir(outbox, rr.TEST_DAY, old.name)
    mirror(pkg)
    row = {r["run_id"]: r for r in night(runs, outbox)["test_day"]}[old.name]
    assert row["action"] == "removed" and row["behind"].endswith(pkg.name)
    assert set(rr.run_files(old)) == {"status.json", "request.json", rr.ARCHIVED_FILE}
    archived = json.loads((old / rr.ARCHIVED_FILE).read_text())
    assert archived["files"][day_runs.SANDBOX_DB] and archived["target"].endswith(pkg.name)
    assert not pkg.exists()                                          # its verified copy is on the external drive
    listed = {r["run_id"]: r for r in day_runs.all_runs(runs.parent / "no-spool", runs, NOW)}[old.name]
    assert listed["state"] == day_runs.DONE and listed["desk_store"] is False   # still listed, never queued again


def test_a_receipt_for_another_manifest_or_a_changed_file_removes_nothing(place):
    runs, outbox = place
    old = make_run(runs, "2026-10-29", "20261029T120000Z")
    make_run(runs, "2026-10-29", "20261030T120000Z")
    night(runs, outbox)
    pkg = rr.package_dir(outbox, rr.TEST_DAY, old.name)
    mirror(pkg)
    (pkg / "manifest.json").write_text((pkg / "manifest.json").read_text() + " ")   # archived again after the copy
    row = {r["run_id"]: r for r in night(runs, outbox)["test_day"]}[old.name]
    assert row["action"] == "waiting" and "changed after its external-drive copy" in row["reason"]
    assert (old / day_runs.SANDBOX_DB).is_file()
    mirror(pkg)
    (old / day_runs.SANDBOX_DB).write_bytes(b"changed")              # not the bytes that were copied
    row = {r["run_id"]: r for r in night(runs, outbox)["test_day"]}[old.name]
    assert row["action"] == "kept" and (old / day_runs.SANDBOX_DB).read_bytes() == b"changed"


def test_listed_runs_are_never_removed_the_newest_stay_whole_older_ones_keep_their_report(place):
    runs, outbox = place
    made = {day: make_run(runs, day) for day in DAYS}                 # one run per recorded day: every one is listed
    night(runs, outbox)
    for pkg in outbox.glob("test-day=*"):
        mirror(pkg)
    rows = {r["run_id"]: r for r in night(runs, outbox)["test_day"]}
    for day in DAYS[:rr.KEEP_DESK_STORES]:                             # whole: never packed, never touched
        assert made[day].name not in rows and (made[day] / day_runs.SANDBOX_DB).is_file()
    for day in DAYS[rr.KEEP_DESK_STORES:]:
        run = made[day]
        assert rows[run.name]["action"] == "removed"
        assert not (run / day_runs.SANDBOX_DB).exists() and not (run / "report_work").exists()
        assert {"report.json", "REPORT.md", "manifest.json", "status.json"} <= set(rr.run_files(run))
        assert day_runs.summary(run.name, runs)["alerts"] == 1          # the page still says what the day found
    view = {r["session"]: r for r in day_runs.days_view(DAYS, day_runs.all_runs(None, runs, NOW))}
    assert [view[d]["state"] for d in DAYS] == [day_runs.DONE] * len(DAYS)


def test_open_runs_and_the_desk_default_run_are_never_touched(place):
    runs, outbox = place
    for day in DAYS[:rr.KEEP_DESK_STORES]:
        make_run(runs, day, state=day_runs.FAILED)                     # the newest listed runs all failed
    running = make_run(runs, "2026-10-29", "20261108T170000Z", state=day_runs.RUNNING)
    done = make_run(runs, "2026-10-29", "20261029T120000Z")             # the newest finished run: the Desk's default
    rows = {r["run_id"] for r in night(runs, outbox)["test_day"]}
    assert running.name not in rows and done.name not in rows
    assert not any(outbox.glob(f"*{done.name}")) and (done / day_runs.SANDBOX_DB).is_file()


def test_unreadable_recorded_days_touch_no_test_a_day_run(place):
    runs, outbox = place
    old = make_run(runs, "2026-10-29", "20261029T120000Z")
    make_run(runs, "2026-10-29", "20261030T120000Z")
    out = night(runs, outbox, days=[])
    assert out["test_day"] == [] and "no recorded days" in out["notes"][0]
    assert not any(outbox.iterdir()) and (old / day_runs.SANDBOX_DB).is_file()


def test_no_new_package_while_too_many_wait_for_the_drive(place):
    runs, outbox = place
    for i in range(rr.MAX_WAITING_PACKAGES):
        (outbox / f"test-day=2026-01-0{i + 1}_20260101T000000Z").mkdir()
    old = make_run(runs, "2026-10-29", "20261029T120000Z")
    make_run(runs, "2026-10-29", "20261030T120000Z")
    row = {r["run_id"]: r for r in night(runs, outbox)["test_day"]}[old.name]
    assert row["action"] == "kept" and "wait for the external" in row["reason"]
    assert not rr.package_dir(outbox, rr.TEST_DAY, old.name).exists()


def make_setup_run(home, stamp, state=day_runs.DONE):
    d = home / f"S{stamp}"
    d.mkdir(parents=True)
    (d / "request.json").write_text(json.dumps({"run_id": d.name, "requested_at": NOW.isoformat(), "config": {}}))
    (d / "status.json").write_text(json.dumps({"run_id": d.name, "state": state}))
    (d / "view.json").write_text(json.dumps({"top_line": "x"}))
    (d / "result.json").write_text("{}" * 500)
    return d


def test_setup_runs_keep_the_newest_listed_and_older_ones_leave_only_behind_a_receipt(place, tmp_path):
    runs, outbox = place
    home, requests = tmp_path / "setup-test", tmp_path / "setup-requests"
    requests.mkdir()
    made = []
    for i in range(setup_runs.RUNS_SHOWN + 2):
        run = make_setup_run(home, (NOW - timedelta(hours=i)).strftime("%Y%m%dT%H%M%SZ"))
        (requests / f"{run.name}.json").write_text((run / "request.json").read_text())
        made.append(run)
    old = made[setup_runs.RUNS_SHOWN:]
    first = night(runs, outbox, setup=home)["setup_runs"]
    assert sorted(r["run_id"] for r in first) == sorted(r.name for r in old)
    assert all(r["action"] == "packed" for r in first) and all((r / "result.json").is_file() for r in old)
    mirror(rr.package_dir(outbox, rr.SETUP_RUN, old[0].name))
    second = {r["run_id"]: r["action"] for r in night(runs, outbox, setup=home)["setup_runs"]}
    assert second == {old[0].name: "removed", old[1].name: "waiting"}
    assert set(rr.run_files(old[0])) == {"status.json", "request.json", rr.ARCHIVED_FILE}
    assert all((r / "view.json").is_file() for r in made[:setup_runs.RUNS_SHOWN])
    assert setup_runs.waiting(requests, home) == []                     # a removed run is never taken as waiting again

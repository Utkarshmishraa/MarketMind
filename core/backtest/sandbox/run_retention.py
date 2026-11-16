"""T-3112 / T-3124: retention of the Test a day and Test a setup run folders, only behind a verified external-drive copy.

    python -m backtest.sandbox.run_retention night      (the after-close chain's job run_retention, after test_day_run)

Measured 8 Nov 2026 (jobs-state, read-only du): test-day 1.9 GB in 8 runs, 103-294 MB each, of which the run's sandbox
copy of the decisions store (sandbox/orchestrator.sqlite3) is 249 MB of a 279 MB run and report_work/ 26 MB; the report
files the page reads (report.json, REPORT.md, events.jsonl, manifest.json) about 5 MB. One run is added every night.
Test a setup runs: about 1.2 MB each (T-3103), none on the live machine yet.

Owner rule (6 Nov 2026): data on D: is deleted only once a verified copy is on the external drive E:. This uses the one
mechanism the Kite archive days use (shared.contracts.archive_copy, deploy/docker/Mirror-Archive.ps1):

1. A run that has to shrink is packed once into the archive outbox (``<outbox>/test-day=<run_id>/`` or
   ``setup-run=<run_id>/``): every file of the run gzip-compressed (a sandbox store packs to about a quarter: 64 MB sample
   -> 13.8 MB at level 6, 8 Nov 2026) plus ``manifest.json`` with each stored file's SHA-256 and the original's.
2. The 04:30 Mirror-Archive.ps1 copies the package to E:\\MarketMind-archive (never pruned there), verifies every file
   on D: and on E:, and writes the receipt ``mirrored.json`` into the package.
3. The next night, with that receipt verified for exactly that manifest (archive_copy.mirrored_blocker) and each file to
   remove still the bytes that were packed, the run's files are removed, ``archived.json`` in the run folder records
   what went where (each file's SHA-256), and the D: package goes (its verified copy is on E:). No package, no receipt,
   a changed file or no drive = nothing is removed (the reason is in the night's output).

What stays (the page's lists, core/backtest/sandbox/day_runs.py days_view and core/backtest/setup_runs.py all_runs):

* never touched: a run that is queued or running, the newest KEEP_DESK_STORES runs the Test a day page lists and the
  run the Desk TEST mode opens by default (testDayLatest: the newest finished run with a window), and the newest
  setup_runs.RUNS_SHOWN setup runs;
* the other runs the Test a day page lists (one per recorded day, day_runs.DAYS_SHOWN days) keep their report files
  (REPORT_KEEP) and lose the sandbox store and report work files: the page still shows what the day found, and says the
  Desk cannot open it (day_runs.state_of desk_store false);
* every other finished run keeps only status.json / request.json / archived.json, so the run stays listed with its
  state and a request is never taken as waiting again.

DB audit 17 Nov 2026: the same night also runs the store rules of backtest.sandbox.store_retention (old gate-store
config versions, migration backups), behind the same kind of verified copy.

Recorded days that cannot be read = no Test a day run is touched (the listed runs are unknown). SIMULATED / TEST data
only; no Kite, no live store, never an order.
"""
from __future__ import annotations

import argparse
import gzip
import json
import os
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

from backtest.sandbox import day_runs
from backtest.sandbox.day_runs import _read_json, _write_json
from shared.contracts import archive_copy

PACKAGE_SCHEMA = "mm.run_archive.v1"
ARCHIVED_FILE = "archived.json"
TEST_DAY, SETUP_RUN = "test-day", "setup-run"
KEEP_DESK_STORES = 5          # one trading week of whole Test a day runs (the Desk TEST slider needs the sandbox store)
MAX_WAITING_PACKAGES = 5      # no E: drive for days: stop packing (each package is ~25 % of a run more on D:)
GZIP_LEVEL = 6
FINAL_STATES = (day_runs.DONE, day_runs.FAILED, day_runs.REFUSED)
STUB_KEEP = frozenset({day_runs.STATUS_FILE, day_runs.REQUEST_FILE, ARCHIVED_FILE})
REPORT_KEEP = STUB_KEEP | {"report.json", "REPORT.md", "events.jsonl", "manifest.json", "passes.jsonl", "engine.log"}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def run_files(run: Path) -> dict[str, Path]:
    """{posix path below the run folder: file} of every file of a run."""
    return {p.relative_to(run).as_posix(): p for p in sorted(run.rglob("*")) if p.is_file()}


def package_dir(outbox: Path, kind: str, run_id: str) -> Path:
    return outbox / f"{kind}={run_id}"


def build_package(run: Path, kind: str, outbox: Path, now: datetime) -> Path:
    """Every file of the run, gzip-compressed, plus manifest.json (Mirror-Archive.ps1 reads ``file`` and ``sha256``).
    Built as a hidden folder and renamed when complete: the mirror never sees half a package."""
    final = package_dir(outbox, kind, run.name)
    tmp = outbox / f".{final.name}.partial"
    if tmp.exists():
        shutil.rmtree(tmp)   # this module's own unfinished package
    entries = []
    for rel, src in run_files(run).items():
        stored = f"files/{rel}.gz"
        out = tmp / stored
        out.parent.mkdir(parents=True, exist_ok=True)
        with open(src, "rb") as fh, open(out, "wb") as dst:
            with gzip.GzipFile(filename="", mode="wb", fileobj=dst, compresslevel=GZIP_LEVEL, mtime=0) as gz:
                shutil.copyfileobj(fh, gz, 1 << 20)
        entries.append({"file": stored, "path": rel, "sha256": archive_copy.sha256_file(out), "bytes": out.stat().st_size,
                        "raw_sha256": archive_copy.sha256_file(src), "raw_bytes": src.stat().st_size})
    _write_json(tmp / "manifest.json", {"schema": PACKAGE_SCHEMA, "kind": kind, "run_id": run.name, "label": day_runs.LABEL
                                        if kind == TEST_DAY else "TEST A SETUP (RESEARCH)", "created_at": now.isoformat(),
                                        "files": entries})
    if final.exists():
        shutil.rmtree(final)   # an older package of this run without a receipt (prune_run checks that first)
    os.replace(tmp, final)
    return final


def _remove(run: Path, rels: list[str]) -> None:
    for rel in rels:
        (run / rel).unlink()
    for d in sorted((p for p in run.rglob("*") if p.is_dir()), key=lambda p: len(p.parts), reverse=True):
        if not any(d.iterdir()):
            d.rmdir()


def prune_run(run: Path, kind: str, keep: frozenset, outbox: Path, now: datetime, *, may_pack: bool = True) -> dict:
    """Shrink one finished run to the files in ``keep``, only behind a verified external copy. Returns what happened:
    {run_id, action: kept | packed | waiting | removed, reason?, removed?}."""
    out = {"run_id": run.name, "kind": kind}
    files = run_files(run)
    drop = [rel for rel in files if rel not in keep]
    if not drop:
        return {**out, "action": "kept", "reason": "nothing to remove"}
    archived = _read_json(run / ARCHIVED_FILE) or {}
    known = archived.get("files") or {}
    if known and all(known.get(rel) == archive_copy.sha256_file(files[rel]) for rel in drop):
        # every file left to remove is the same bytes as the run's verified external copy (an earlier night's package)
        _remove(run, drop)
        return {**out, "action": "removed", "removed": len(drop), "behind": archived.get("target")}
    pkg = package_dir(outbox, kind, run.name)
    manifest = _read_json(pkg / "manifest.json")
    if manifest is None:
        if not may_pack:
            return {**out, "action": "kept", "reason": f"{MAX_WAITING_PACKAGES} packages already wait for the external "
                                                       "drive copy; no new package until they are copied"}
        build_package(run, kind, outbox, now)
        return {**out, "action": "packed", "reason": "packed into the archive outbox; removed after its verified "
                                                     "external-drive copy (Mirror-Archive.ps1)"}
    blocker = archive_copy.mirrored_blocker(pkg, manifest)
    packed = {e.get("path"): e.get("raw_sha256") for e in manifest.get("files") or [] if isinstance(e, dict)}
    changed = [rel for rel in drop if packed.get(rel) != archive_copy.sha256_file(files[rel])]
    if changed:
        if blocker is not None and may_pack:   # not copied yet: pack again with what the run holds now
            build_package(run, kind, outbox, now)
            return {**out, "action": "packed", "reason": f"the run changed after it was packed ({changed[0]}); packed again"}
        return {**out, "action": "kept", "reason": f"{changed[0]} differs from its external-drive copy; kept"}
    if blocker is not None:
        return {**out, "action": "waiting", "reason": blocker}
    receipt = _read_json(pkg / archive_copy.RECEIPT) or {}
    _write_json(run / ARCHIVED_FILE, {"schema": PACKAGE_SCHEMA, "run_id": run.name, "kind": kind, "at": now.isoformat(),
                                      "target": receipt.get("target"), "receipt_at": receipt.get("at"),
                                      "manifest_sha256": receipt.get("manifest_sha256"), "files": packed})
    _remove(run, drop)
    shutil.rmtree(pkg)   # D:'s package: its copy on the external drive verified (the receipt above)
    return {**out, "action": "removed", "removed": len(drop), "behind": receipt.get("target")}


def _final(run: Path) -> bool:
    return (_read_json(run / day_runs.STATUS_FILE) or {}).get("state") in FINAL_STATES


def _waiting_packages(outbox: Path) -> int:
    return sum(1 for p in outbox.glob("*=*") if p.name.split("=", 1)[0] in (TEST_DAY, SETUP_RUN)
               and not (p / archive_copy.RECEIPT).is_file())


def test_day_plan(runs_list: list[dict], days: list[str]) -> tuple[set[str], set[str]] | None:
    """(whole, report) run ids: never touched / keep their report files. None when the recorded days are unknown."""
    if not days:
        return None
    listed = [r["run_id"] for r in day_runs.days_view(days, runs_list) if r.get("run_id")]
    whole = set(listed[:KEEP_DESK_STORES])
    whole |= {r["run_id"] for r in runs_list if r["state"] in day_runs.OPEN_STATES}
    latest = next((r for r in runs_list if r["state"] == day_runs.DONE and r.get("window")), None)
    if latest:
        whole.add(latest["run_id"])   # the run the Desk TEST mode opens when none is picked
    return whole, set(listed) - whole


def night(now: datetime | None = None, *, runs: Path | None = None, requests: Path | None = None,
          setup_runs_dir: Path | None = None, outbox: Path | None = None, days: list[str] | None = None) -> dict:
    """One pass over both kinds; {test_day: [...], setup_runs: [...], notes: [...]}."""
    from backtest import setup_runs
    now = now or _now()
    runs, setup_runs_dir = runs or day_runs.runs_dir(), setup_runs_dir or setup_runs.runs_dir()
    outbox = outbox or archive_copy.outbox()
    result: dict = {"test_day": [], "setup_runs": [], "notes": []}
    if not outbox.is_dir():
        result["notes"].append(f"no archive outbox at {outbox}: nothing packed or removed")
        return result
    budget = MAX_WAITING_PACKAGES - _waiting_packages(outbox)

    def one(run: Path, kind: str, keep: frozenset, key: str) -> None:
        nonlocal budget
        row = prune_run(run, kind, keep, outbox, now, may_pack=budget > 0)
        budget -= row["action"] == "packed"
        result[key].append(row)

    if runs is not None and runs.is_dir():
        runs_list = day_runs.all_runs(requests, runs, now)
        plan = test_day_plan(runs_list, days if days is not None else day_runs.recorded_days())
        if plan is None:
            result["notes"].append("no recorded days could be read: no Test a day run touched")
        else:
            whole, report = plan
            for run in sorted(p for p in runs.iterdir() if p.is_dir()):
                if not _valid_test_day(run.name) or run.name in whole or not _final(run):
                    continue
                one(run, TEST_DAY, REPORT_KEEP if run.name in report else STUB_KEEP, "test_day")
    if setup_runs_dir is not None and setup_runs_dir.is_dir():
        folders = sorted((p for p in setup_runs_dir.iterdir() if p.is_dir() and setup_runs.RUN_ID.match(p.name)),
                         key=lambda p: p.name, reverse=True)
        for run in folders[setup_runs.RUNS_SHOWN:]:
            if _final(run):
                one(run, SETUP_RUN, STUB_KEEP, "setup_runs")
    # DB audit 17 Nov 2026: the old gate-store versions and the migration backups, behind the same verified copy
    from backtest.sandbox import store_retention
    result["stores"] = store_retention.night(now, outbox=outbox)
    return result


def _valid_test_day(name: str) -> bool:
    try:
        day_runs._valid_run_id(name)
    except day_runs.TestDayError:
        return False
    return True


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Test a day / Test a setup run retention behind a verified E: copy.")
    parser.add_argument("command", choices=("night",))
    parser.parse_args(argv)
    print(json.dumps(night(), sort_keys=True), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())

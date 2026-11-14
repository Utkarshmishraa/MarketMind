"""T-2585: one finished SIMULATED Test-a-day run for the LOCAL copy, so a fresh clone's Desk shows its TEST lane.

    python -m backtest.sandbox.sample_run --requests <test-day requests dir> --runs <test-day runs dir>

`mm dev up` (deploy/docker/Run-Docker.ps1, dev stack only) runs it in a one-off container of the dev ideas image over
the dev stack's own volumes. It writes nothing when any Test-a-day request exists already (a real run, or the sample
from an earlier start), so it never replaces a run the developer made.

What it writes is the shape the read side (backtest.sandbox.day_runs: all_runs, summary, report, desk_at) serves, and
every piece is labelled: the request and status carry day_runs.LABEL ("TEST / HISTORICAL REPLAY (SIMULATED)"),
manifest and report start with "SIMULATED", each inbox row's title ends "(SIMULATED)", payloads say simulated and
sample, and the sandbox inbox is a test inbox. Nothing here reads Kite, a live store or the network; the figures are
made up and say so. It is never run on the live stack (the production branch of Run-Docker.ps1 never calls it).
"""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
from pathlib import Path

from backtest.sandbox import day_runs
from shared.session import IST   # the Test-a-day sandbox's one IST zone

SESSION = "2026-10-23"   # a past, verified session day; the run is a made-up sample of it, not a replay of its data
RUN_ID = f"{SESSION}_20261023T120000Z"
SAMPLE_NOTE = "SAMPLE: made-up rows for the local copy, not a replay of recorded data"
ROWS = (   # (minutes after 09:15 IST, symbol, side, entry, stop, target)
    (35, "NIFTY", "CE", 112.0, 96.0, 140.0),
    (95, "BANKNIFTY", "PE", 248.0, 214.0, 300.0),
)


def _at(minutes: int) -> datetime:
    return datetime.fromisoformat(f"{SESSION}T09:15:00").replace(tzinfo=IST) + timedelta(minutes=minutes)


def _inbox(db: Path) -> int:
    from ideas.inbox import Inbox
    inbox = Inbox(db, test=True)
    inbox.initialize()
    for minutes, symbol, side, entry, stop, target in ROWS:
        event_id = f"sample:{symbol}:{side}:{minutes}"
        payload = {"simulated": True, "sample": True, "label": day_runs.LABEL, "note": SAMPLE_NOTE, "symbol": symbol,
                   "option_type": side, "entry": entry, "stop": stop, "targets": [target], "family": "SAMPLE"}
        inbox.accept(event_id=event_id, source="TEST_DAY_SAMPLE", category="NEW_IDEA", symbol=symbol,
                     title=f"{symbol} {side} sample idea (SIMULATED)",
                     message=f"{SAMPLE_NOTE}: {symbol} {side} entry {entry}, stop {stop}, target {target}",
                     payload=payload, event_at=_at(minutes).isoformat())
        with inbox.connect() as conn:   # received inside the simulated session, so the TEST slider shows it
            conn.execute("UPDATE notification_inbox SET received_at=? WHERE event_id=?",
                         (_at(minutes).astimezone(timezone.utc).isoformat(), event_id))
    # the run is FINISHED once status.json says DONE and the Desk reads it immutable (day_runs._ro, which ignores a
    # -wal file): close this thread's pooled connection (the inbox schema migration's) so the last close folds the
    # WAL into the file before the status is written, also when seed() runs inside a longer-lived process
    from shared.observability.sqlite_pool import close_thread
    close_thread()
    return len(ROWS)


def seed(requests: Path, runs: Path, now: datetime | None = None) -> dict | None:
    """Write the sample run when no Test-a-day request exists; returns its request, or None when nothing was written."""
    if requests.is_dir() and any(requests.glob("*.json")):
        return None
    now = now or datetime.now(timezone.utc)
    window = {"start": _at(0).isoformat(), "end": _at(390).isoformat()}
    out = runs / RUN_ID
    rows = _inbox(out / "sandbox" / "orchestrator.sqlite3")
    banner = f"SIMULATED: sample run for {SESSION}, not live and not a replay of recorded data; figures are made up"
    day_runs._write_json(out / "manifest.json", {"label": banner, "session": SESSION, "window": window,
                                                 "status": "DONE", "sample": True})
    day_runs._write_json(out / "report.json", {
        "label": banner, "simulated": True, "sample": True, "basis": "PAPER", "session": SESSION,
        "run": {"status": "DONE", "aborted": False}, "note": SAMPLE_NOTE,
        "sim": {"alerts": [{"event_id": f"sample:{r[1]}:{r[2]}:{r[0]}", "symbol": r[1], "entered": True} for r in ROWS],
                "watch_only": []},
        "diff": {"counts": {}}, "data_gaps": [], "live_unavailable": "sample run: no live record to compare"})
    day_runs._write_json(out / day_runs.STATUS_FILE, {"run_id": RUN_ID, "session": SESSION, "label": day_runs.LABEL,
                                                      "state": day_runs.DONE, "sample": True,
                                                      "started_at": now.isoformat(), "finished_at": now.isoformat()})
    request = {"run_id": RUN_ID, "session": SESSION, "requested_at": now.isoformat(), "label": day_runs.LABEL,
               "sample": True}
    day_runs._write_json(requests / f"{RUN_ID}.json", request)
    return {**request, "inbox_rows": rows}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--requests", required=True, type=Path)
    ap.add_argument("--runs", required=True, type=Path)
    a = ap.parse_args(argv)
    done = seed(a.requests, a.runs)
    print(f"sample Test-a-day run {RUN_ID} written ({day_runs.LABEL})" if done
          else "sample Test-a-day run: a request exists already, nothing written")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

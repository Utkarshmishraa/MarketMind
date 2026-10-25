"""T-1393 (Test a day 8/8, first slice): the headless candidate batch. The OPEN alert candidates of the nightly search
(orchestrator.alert_candidates, T-1850: grid, development Holm, holdout scored once, all there) are each run as a whole
recorded day through the live idea lanes (replay_lab.sandbox.run_day ``--override``), within one night budget.

    python -m replay_lab.sandbox.candidates --runs /dev/shm/cand --sessions 2026-10-22 --budget-minutes 120

* Queue: every (candidate, session) pair, newest session first, while the estimated wall time fits the budget
  (``--minutes-per-run``, default the measured full day of 24 Oct, T-1595); the rest is NOT_RUN_BUDGET, never dropped
  silently.
* Night hold (T-1858, the 02:00 job in config/batches.yaml): a pair starts only while its estimated run ends before the
  next night hold (the Kite blackout or the pre-open guard, batch_scheduler.jobs, the jobs runner's own rule); the rest
  is NOT_RUN_HOLD, so the batch never runs into the market-hours window.
* Each run: its own folder ``<runs>/<candidate slug>/<session>``, run_day with the candidate's overrides (written to
  that folder only, never mia/config), one at a time.
* Every attempted pair is one row of the one trial ledger (replay_lab.trial_ledger), scope SANDBOX: it counts towards
  the bar a result must clear. No verdict here: the statistics stay in alert_candidates (one engine per job).

Labelled SIMULATED / TEST throughout. No Kite, no network (run_day's guard), never an order, never a rule change.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

LABEL = "TEST / HISTORICAL REPLAY (SIMULATED) - candidate run"
SCOPE = "SANDBOX"
MINUTES_PER_RUN = 24.0   # a full recorded day measured 24 min on 24 Oct (T-1595)
RAN, FAILED, NOT_RUN_BUDGET, NOT_RUN_HOLD = "RAN", "FAILED", "NOT_RUN_BUDGET", "NOT_RUN_HOLD"
CONFIG_ERROR = 2         # batches.yaml config_error_exit_codes: no runs folder configured


def from_open_rows(rows: list[dict]) -> list[dict]:
    """OPEN evaluation rows (alert_candidates.CandidateStore.open_rows) -> [{candidate_id, overrides: {dotted: value}}]."""
    seen, out = set(), []
    for row in rows:
        if row["candidate_id"] in seen:
            continue
        seen.add(row["candidate_id"])
        out.append({"candidate_id": row["candidate_id"],
                    "overrides": {f"staged.{row['param']}": json.loads(row["value_json"])}})
    return out


def slug(candidate_id: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", candidate_id).strip("_")[:80] or "candidate"


def plan(candidates: list[dict], sessions: list[str], budget_minutes: float,
         minutes_per_run: float = MINUTES_PER_RUN) -> tuple[list[dict], list[dict]]:
    """(queued, not run): every pair, newest session first, while the estimated time fits the night budget."""
    pairs = [{"candidate_id": c["candidate_id"], "overrides": c["overrides"], "session": s}
             for s in sorted(sessions, reverse=True) for c in candidates]
    fits = max(0, int(budget_minutes // minutes_per_run)) if minutes_per_run > 0 else len(pairs)
    return pairs[:fits], pairs[fits:]


def command(pair: dict, out: Path, extra: list[str] | None = None) -> list[str]:
    cmd = [sys.executable, "-m", "replay_lab.sandbox.run_day", "--date", pair["session"], "--out", str(out)]
    for key, value in sorted(pair["overrides"].items()):
        cmd += ["--override", f"{key}={json.dumps(value)}"]
    return cmd + list(extra or [])


def seconds_to_night_hold(now: datetime) -> float | None:
    """Seconds until the next night hold (0 while one is on; None if none within 4 days): the jobs runner's rule."""
    from batch_scheduler.jobs import ExchangeCalendar, load_settings, night_hold_reason, night_hold_starts
    settings = load_settings()
    is_trading = ExchangeCalendar(settings.calendar_file).is_trading_day
    if night_hold_reason(settings, now, is_trading):
        return 0.0
    starts = night_hold_starts(settings, now, now + timedelta(days=4), is_trading)
    return (starts[0] - now).total_seconds() if starts else None


def run_batch(candidates: list[dict], sessions: list[str], runs: Path, ledger: Path, budget_minutes: float, *,
              minutes_per_run: float = MINUTES_PER_RUN, runner=None, extra: list[str] | None = None,
              now: datetime | None = None, clock=None, hold_seconds=None) -> dict:
    """Run the queue; ``runner(cmd, timeout_s)`` -> None | reason (default day_runs' child runner). Returns the batch
    summary; appends one SANDBOX trial row per attempted pair (run or failed) to ``ledger``. Before each pair
    ``hold_seconds(clock())`` (default seconds_to_night_hold) must leave room for one run, else the rest is NOT_RUN_HOLD."""
    from replay_lab import trial_ledger
    from replay_lab.sandbox import day_runs
    runner = runner or day_runs._child
    stamp = (now or datetime.now(timezone.utc)).isoformat()
    queued, skipped = plan(candidates, sessions, budget_minutes, minutes_per_run)
    clock = clock or (lambda: datetime.now(timezone.utc))
    hold_seconds = hold_seconds or seconds_to_night_hold
    results, held = [], []
    for i, pair in enumerate(queued):
        left = hold_seconds(clock())
        if left is not None and left < minutes_per_run * 60:
            held = queued[i:]
            break
        out = Path(runs) / slug(pair["candidate_id"]) / pair["session"]
        error = runner(command(pair, out, extra), day_runs.TIMEOUT_S)
        manifest = day_runs._read_json(out / "manifest.json") or {}
        row = {"candidate_id": pair["candidate_id"], "session": pair["session"], "run": str(out),
               "state": FAILED if error else RAN, "error": error, "status": manifest.get("status"),
               "fingerprint": manifest.get("fingerprint"), "sim": manifest.get("sim", {}).get("ideas_opened")}
        results.append(row)
        trial_ledger.append_numbered(ledger, {"source": "TEST_DAY", "scope": SCOPE, "family": "STAGED",
                                              "variant": pair["candidate_id"], "session": pair["session"],
                                              "ticket": "T-1393", "evaluated_at": stamp, "status": row["state"],
                                              "overrides": pair["overrides"]})
    results += [{"candidate_id": p["candidate_id"], "session": p["session"], "state": NOT_RUN_HOLD} for p in held]
    results += [{"candidate_id": p["candidate_id"], "session": p["session"], "state": NOT_RUN_BUDGET} for p in skipped]
    return {"label": LABEL, "generated_at": stamp, "budget_minutes": budget_minutes,
            "minutes_per_run": minutes_per_run, "ran": sum(r["state"] == RAN for r in results),
            "failed": sum(r["state"] == FAILED for r in results), "not_run_hold": len(held),
            "not_run_budget": len(skipped), "runs": results}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="T-1393 headless candidate batch (SIMULATED; no Kite, no orders, "
                                                 "never a rule change).")
    parser.add_argument("--runs", help="the batch folder (one run folder per candidate and day; default "
                                       "<MIA_TEST_DAY_RUNS_DIR>/candidates/<first session>)")
    parser.add_argument("--sessions", nargs="+", required=True, help="recorded sessions, YYYY-MM-DD")
    parser.add_argument("--budget-minutes", type=float, required=True, help="the night budget for the whole batch")
    parser.add_argument("--minutes-per-run", type=float, default=MINUTES_PER_RUN)
    parser.add_argument("--db", help="trading database with the paper-ledger side file (default ORCHESTRATOR_DB_PATH)")
    parser.add_argument("--ledger", help="trial ledger file (default replay_lab.trial_ledger.ledger_path())")
    args = parser.parse_args(argv)
    from replay_lab.sandbox import day_runs
    home = day_runs.runs_dir()
    if not args.runs and home is None:
        print(f"no --runs and no {day_runs.RUNS_ENV}: nowhere to write the candidate runs", file=sys.stderr)
        return CONFIG_ERROR
    args.runs = args.runs or str(home / "candidates" / sorted(args.sessions)[-1])
    from orchestrator.alert_candidates import CandidateStore
    from orchestrator.config import trading_db_path
    from orchestrator.paper_ledger import PaperLedger, ledger_path
    from replay_lab import trial_ledger
    db = Path(args.db) if args.db else trading_db_path()
    candidates = from_open_rows(CandidateStore(PaperLedger(ledger_path(db))).open_rows())
    ledger = Path(args.ledger) if args.ledger else trial_ledger.ledger_path()
    result = run_batch(candidates, args.sessions, Path(args.runs), ledger, args.budget_minutes,
                       minutes_per_run=args.minutes_per_run)
    Path(args.runs).mkdir(parents=True, exist_ok=True)
    (Path(args.runs) / "batch.json").write_text(json.dumps(result, indent=1, default=str), encoding="utf-8")
    print(json.dumps({k: result[k] for k in ("label", "ran", "failed", "not_run_hold", "not_run_budget")}))
    return 1 if result["failed"] else 0


if __name__ == "__main__":
    sys.exit(main())

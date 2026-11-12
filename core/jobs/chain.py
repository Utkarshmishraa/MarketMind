"""The one after-close chain's summary (T-2063, owner 26 Oct 2026).

    python -m jobs.chain --session YYYY-MM-DD     # the chain's last job (config/batches.yaml chain_summary)
    python -m jobs.chain --session YYYY-MM-DD --print

The chain is every job of config/batches.yaml in its listed order, run in one pass after the close (the runner). Its
last job, ``chain_summary``, checks every other job's recorded result for the session (state.json, read-only), and
writes ONE summary next to the scheduler state: ``chain/<session>.json`` and ``chain/latest.json``. The summary says
which jobs succeeded, failed, waited or never ran, when the chain ended, and, from the MEASURED run times of the last
``HISTORY_SESSIONS`` sessions, at about what time the machine can close on a typical and on the worst night. The
decisions service shows it on System > Jobs (GET /api/ideas/batch-health ``chain``); the host watchdog reads
``done`` to stop the stack for the night (deploy/docker/rest_cycle.py). Never runs a job, never touches Kite or orders.

T-3203 (owner 7 Nov 2026): the summary also carries ONE morning ready line (``ready_line``): what changed overnight
(priority list promotions and drops, confidence moves, the lane scorecard's headline) and what waits for the owner's
approval (research-loop candidates, a lane challenger), from backtest.research.overnight. The night's snapshot is kept
in the summary (``overnight``), so the next night compares with it; the morning start prints the line.
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from shared.contracts import batch_result as job_result
from jobs.jobs import IST, Job, Settings, load_settings, not_before_at

SUMMARY_JOB = "chain_summary"
# How many past sessions' measured run times give the typical / worst chain length (owner 26 Oct: "last 5-10 sessions")
HISTORY_SESSIONS = 10
DIR_NAME = "chain"
FINAL = ("SUCCESS", "FAILED", "TIMEOUT", "SKIPPED", "DEFERRED")
OK_STATES = ("SUCCESS",)


def chain_dir(settings: Settings) -> Path:
    return Path(settings.state_file).parent / DIR_NAME


def chain_jobs(settings: Settings) -> list[Job]:
    """The chain in its order (config order), without the summary job itself."""
    return [job for job in settings.jobs if job.name != SUMMARY_JOB]


def _minutes(record: dict) -> float | None:
    try:
        start = datetime.fromisoformat(record["started_at"])
        end = datetime.fromisoformat(record["finished_at"])
    except (KeyError, TypeError, ValueError):
        return None
    return max(0.0, (end - start).total_seconds() / 60)


def measured(settings: Settings, state: dict, before: date, sessions: int = HISTORY_SESSIONS) -> dict[str, list[float]]:
    """Per job, the run minutes recorded for its last ``sessions`` sessions up to ``before`` (inclusive): only runs
    that did work (SUCCESS, FAILED, TIMEOUT); a deferred or skipped record measures nothing."""
    out: dict[str, list[float]] = {}
    for job in chain_jobs(settings):
        records = (state.get("jobs") or {}).get(job.name) or {}
        keys = sorted(k for k in records if k <= before.isoformat())[-sessions:]
        values = [_minutes(records[k]) for k in keys
                  if isinstance(records[k], dict) and records[k].get("status") in ("SUCCESS", "FAILED", "TIMEOUT")]
        out[job.name] = [v for v in values if v is not None]
    return out


def chain_start(settings: Settings, session: date) -> datetime:
    """The chain's start for ``session``: the earliest due time of its jobs (the first batch slot, close + 30 min)."""
    return min(job.due_at(session, settings.close_on(session)) for job in chain_jobs(settings))


def expected_end(settings: Settings, session: date, minutes: dict[str, list[float]], pick) -> datetime:
    """The chain walked in order from its start: each job waits for its not_before time, then takes ``pick(values)``
    of its measured minutes (0 when never measured)."""
    at = chain_start(settings, session)
    for job in chain_jobs(settings):
        later, _ = not_before_at(settings, job, session)
        if later is not None and later.year < 9999:
            at = max(at, later)
        values = minutes.get(job.name) or []
        at += timedelta(minutes=pick(values) if values else 0.0)
    return at


def _retrying(record: dict) -> bool:
    """A failed job the runner still tries again for this session (a back-off pass or a Kite login is due)."""
    return (record.get("status") in ("FAILED", "TIMEOUT") and not record.get("stopped")
            and bool(record.get("next_attempt_at") or record.get("retry_until")))


def summarize(settings: Settings, state: dict, session: date, now: datetime, overnight: dict | None = None,
              previous: dict | None = None) -> dict:
    """The chain's summary for ``session`` (pure: state and clock are given).

    T-2098: ``done`` means nothing of the chain is still to come: every job ran, none waits (DEFERRED / SKIPPED) and no
    failed job has a retry pending. ``close_line`` is the one "Machine can close at ~HH:MM IST" sentence: the chain's
    real end once done, else the estimate from measured run times; ``line`` (System > Jobs, the morning start) ends
    with it. T-3203: with the night's ``overnight`` snapshot (and the ``previous`` night's), ``ready_line`` says what
    changed and what waits for the owner's approval."""
    rows, counts = [], {"ok": 0, "failed": 0, "waiting": 0, "not_run": 0}
    retrying: list[str] = []
    for job in chain_jobs(settings):
        record = ((state.get("jobs") or {}).get(job.name) or {}).get(session.isoformat()) or {}
        status = record.get("status") or "NOT_RUN"
        bucket = ("ok" if status in OK_STATES else "failed" if status in ("FAILED", "TIMEOUT")
                  else "waiting" if status in ("DEFERRED", "SKIPPED") else "not_run")
        counts[bucket] += 1
        if _retrying(record):
            retrying.append(job.name)
        rows.append({"job": job.name, "status": status, "minutes": round(_minutes(record), 1) if record else None,
                     "started_at": record.get("started_at"), "finished_at": record.get("finished_at"),
                     "reason": record.get("reason")})
    finished = [r["finished_at"] for r in rows if r["finished_at"]]
    minutes = measured(settings, state, session)
    sessions_measured = max((len(v) for v in minutes.values()), default=0)
    typical = expected_end(settings, session, minutes, statistics.median)
    worst = expected_end(settings, session, minutes, max)
    failed = [r["job"] for r in rows if r["status"] in ("FAILED", "TIMEOUT")]
    waiting = [r["job"] for r in rows if r["status"] in ("DEFERRED", "SKIPPED")]
    done = counts["not_run"] == 0 and not waiting and not retrying
    estimate = (f"~{typical.astimezone(IST):%H:%M} IST (typical), ~{worst.astimezone(IST):%H:%M} at the worst "
                f"(measured over the last {sessions_measured} session(s))")
    if done:
        ended = max(datetime.fromisoformat(f) for f in finished) if finished else now
        close_line = f"Machine can close at ~{ended.astimezone(IST):%H:%M} IST: the chain has ended (estimate {estimate})."
    else:
        close_line = f"Machine can close at {estimate}."
    # T-2098: the critical jobs (config/batches.yaml critical: true) that are not SUCCESS: the night rest waits for them
    critical = [job.name for job in chain_jobs(settings) if job.critical]
    by_name = {r["job"]: r for r in rows}
    critical_not_ok = [{"job": name, "status": by_name[name]["status"], "reason": by_name[name]["reason"]}
                       for name in critical if by_name[name]["status"] not in OK_STATES]
    if done and critical_not_ok:
        close_line = ("Machine stays up: " + "; ".join(
            f"{c['job']} {c['status'].lower().replace('_', ' ')}" + (f" ({c['reason']})" if c["reason"] else "")
            for c in critical_not_ok) + ".")
    day = f"{session:%a} {session.day} {session:%b}"
    line = (f"After-close chain for {day}: {counts['ok']} of {len(rows)} jobs succeeded"
            + (f", {len(failed)} failed ({', '.join(failed)})" if failed else "")
            + (f", {len(retrying)} to be tried again ({', '.join(retrying)})" if retrying else "")
            + (f", {len(waiting)} waiting ({', '.join(waiting)})" if waiting else "")
            + (f", {counts['not_run']} not run yet" if counts["not_run"] else "") + ". " + close_line)
    ready_line = None
    if overnight:
        from backtest.research import overnight as overnight_words   # the jobs domain's own research package
        ready_line = overnight_words.line(overnight, previous)
    return {"session": session.isoformat(), "checked_at": now.astimezone(timezone.utc).isoformat(), "done": done,
            "verdict": "OK" if done and not failed else ("FAILED" if failed else "INCOMPLETE"),
            "started_at": chain_start(settings, session).isoformat(),
            "finished_at": max(finished) if finished else None, "counts": counts, "jobs": rows,
            "failed": failed, "waiting": waiting, "retrying": retrying,
            "critical": critical, "critical_not_ok": critical_not_ok,
            "machine_can_close_at": {"typical": typical.isoformat(), "worst": worst.isoformat(),
                                     "sessions_measured": sessions_measured},
            "close_line": close_line, "line": line,
            "overnight": overnight, "ready_line": ready_line}


def previous_overnight(settings: Settings, session: date) -> dict | None:
    """The newest earlier night's snapshot (its own chain summary file), or None on the first night."""
    folder = chain_dir(settings)
    if not folder.is_dir():
        return None
    for path in sorted(folder.glob("????-??-??.json"), reverse=True):
        if path.stem >= session.isoformat():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(data, dict) and isinstance(data.get("overnight"), dict):
            return data["overnight"]
    return None


def write(settings: Settings, summary: dict) -> Path:
    folder = chain_dir(settings)
    folder.mkdir(parents=True, exist_ok=True)
    body = json.dumps(summary, indent=1, sort_keys=True)
    for name in (f"{summary['session']}.json", "latest.json"):
        tmp = folder / f"{name}.tmp"
        tmp.write_text(body, encoding="utf-8")
        tmp.replace(folder / name)
    return folder / f"{summary['session']}.json"


def read_latest(settings: Settings) -> dict | None:
    """The newest written summary (read-only; None when none was written or it is unreadable)."""
    try:
        data = json.loads((chain_dir(settings) / "latest.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="The after-close chain's summary (T-2063)")
    parser.add_argument("--session", type=date.fromisoformat, required=True)
    parser.add_argument("--print", action="store_true", help="print the summary, write nothing")
    args = parser.parse_args(argv)
    from jobs.runner import StateStore
    settings = load_settings()
    try:
        from backtest.research import overnight as overnight_words
        night = overnight_words.snapshot(args.session.isoformat())
    except Exception as exc:  # noqa: BLE001 - the ready line is advice: an unreadable output never stops the summary
        print(f"overnight snapshot unavailable: {type(exc).__name__}: {exc}", file=sys.stderr)
        night = None
    summary = summarize(settings, StateStore(settings.state_file).load(quarantine=False), args.session,
                        datetime.now(timezone.utc), night, previous_overnight(settings, args.session))
    if args.print:
        print(json.dumps(summary, indent=1))
        return 0
    path = write(settings, summary)
    job_result.report(1, 1, 1, detail=summary["line"])
    print(f"{summary['line']} ({path})")
    if summary["ready_line"]:
        print(summary["ready_line"])
    return 0


if __name__ == "__main__":
    sys.exit(main())

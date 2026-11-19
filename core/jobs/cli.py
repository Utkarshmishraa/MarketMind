"""Batch scheduler CLI (T-024).

    python -m jobs.cli run [--job NAME ...] [--dry-run]
    python -m jobs.cli run --job NAME --force-session YYYY-MM-DD   # deliberate re-run
    python -m jobs.cli status
    python -m jobs.cli list
    python -m jobs.cli rebuild-wait   # one plain line: when the queued backtest rebuild starts (the deploy prints it)

`run` is used by both the after-close timer and the on-boot recovery service: it always catches up on
missed sessions, so the two are the same command.

Exit codes: 0 all due jobs succeeded or were SKIPPED (missing module) / nothing was due;
1 at least one job FAILED or TIMED OUT (retried by a later run within the T-930 cap: a transient failure after a
growing back-off, a permanent one not before the next session); 2 configuration error;
75 another run holds the lock (EX_TEMPFAIL).
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date

from jobs.jobs import ConfigError, load_settings
from jobs.runner import EXIT_CONFIG, Runner


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Exchange-aware daily batch scheduler (T-024)")
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run", help="run due and missed jobs")
    run.add_argument("--job", action="append", help="limit to these job names")
    run.add_argument("--dry-run", action="store_true", help="print what would run")
    run.add_argument("--force-session", type=date.fromisoformat,
                     help="run the selected jobs for this session even if they already succeeded")
    run.add_argument("--allow-market-hours", action="store_true",
                     help="with --force-session: let a Kite-heavy / CPU-heavy job run inside the live window (logged)")
    run.add_argument("--cause", default=None,
                     help="why the scheduler loop started this pass (slot / startup / retry / login), logged with the plan")
    sub.add_parser("status", help="last successful session per job")
    sub.add_parser("list", help="configured jobs")
    sub.add_parser("rebuild-wait", help="when the backtest rebuild a deploy queued starts, in one plain line")
    args = parser.parse_args(argv)
    if args.command == "rebuild-wait":
        # T-4060: the deploy (deploy/docker/Run-Docker.ps1) reads this line with `docker exec <jobs> python -m jobs.cli
        # rebuild-wait`: plain words in argv only. Its old `python -c "from jobs import loop; ..."` lost its quotes on
        # the way from Windows PowerShell 5.1 to docker.exe, Python wrote a SyntaxError on stderr and a good start or
        # deploy ended "FAILED (Run-Docker exit 1)". Read-only; before the log mirror, so it prints once.
        from jobs import loop
        print(loop.rebuild_wait_line())
        return 0
    from shared.observability.container_stream import mirror_to_container
    mirror_to_container()   # T-3417: a run started by hand (docker exec) also shows in `docker logs`
    try:
        settings = load_settings()
    except ConfigError as exc:
        print(f"config error: {exc}", file=sys.stderr)
        return EXIT_CONFIG
    if args.command == "list":
        for job in settings.jobs:
            when = (f"close+{job.after_close_minutes}m" if job.at_ist is None else job.at_ist.strftime("%H:%M IST"))
            when += (" night-hold" if job.night_hold else "") + (f" after {job.not_before}" if job.not_before else "")
            print(f"{job.name:18} {job.module:42} {when:14} catch_up={job.catch_up} timeout={job.timeout_seconds}s "
                  f"retries={job.max_retries} output_required={job.require_output}")
        return 0
    if args.command == "status":
        print(json.dumps(Runner(settings).status(), indent=1))
        return 0
    names = set(args.job or [])
    unknown = names - {job.name for job in settings.jobs}
    if unknown:
        print(f"unknown job(s): {', '.join(sorted(unknown))}", file=sys.stderr)
        return EXIT_CONFIG
    if args.force_session and not names:
        print("--force-session needs --job", file=sys.stderr)
        return EXIT_CONFIG
    telemetry = None
    if not args.dry_run:
        from shared.observability.client import configure
        telemetry = configure("BATCH_SCHEDULER")
    try:
        code, outcomes, planned = Runner(settings).run(only=names or None, dry_run=args.dry_run,
                                                       force_session=args.force_session,
                                                       allow_market_hours=args.allow_market_hours,
                                                       cause=args.cause)
    finally:
        if telemetry is not None:
            telemetry.close()
    if args.dry_run:
        print("\n".join(f"would run {job} for {session}" for job, session in planned) or "nothing due")
    for outcome in outcomes:
        print(f"{outcome.job} {outcome.session}: {outcome.status}"
              + (f" ({outcome.reason})" if outcome.reason else "") + f" attempts={outcome.attempts}"
              + (f" · {outcome.result}" if outcome.result else ""))
    if not args.dry_run and not outcomes and code == 0:
        print("nothing due")
    if code == 75:
        print("another jobs run is active; exiting", file=sys.stderr)
    return code


if __name__ == "__main__":
    sys.exit(main())

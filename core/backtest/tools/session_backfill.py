"""T-3187 made automatic (owner 7 Nov 2026): the after-close chain's backfill of one session's never-recorded 1-minute bars.

    python -m backtest.tools.session_backfill --session 2026-11-06 --max-reads 1200

No second history path: the plan, the reads, the merge and the resumable ledger ``minute_history/backfill_ledger.json`` are
``fetch_minute_history.backfill`` for that one session, both sets (stocks without derivatives, option contracts). A stock whose
stream bars are complete for the day costs no read. The coverage goes to ``reconcile/backfill_coverage-<session>.json``, beside the
capture check, also when the run stops; System > Data shows its line, no alert.

No Kite login: exit 77, the loop runs it again after the next login. Market-data gone: exit 1, its error last on stderr
(DEPENDENCY_DOWN through ``depends_on``). In the change freeze, or with the read budget spent: DEFERRED, the next pass carries on.
More than MAX_FAILED_SHARE of the reads refused or failed: exit 1, the runner's back-off tries again, and that failure is the
only thing that raises an incident. Reads only from Kite through market-data's limiter (caller replay-lab, the bulk lane); never
an order, and the collector's files are never written."""
from __future__ import annotations

import argparse
import asyncio
import sys
from datetime import date, datetime
from pathlib import Path

import httpx

from backtest.kite_session import KiteSessionInvalid, exit_session_invalid
from backtest.tools import backfill_coverage as coverage
from backtest.tools import fetch_minute_history as archive
from backtest.tools.fetch_minute_history import BACKFILL_FIRST, IST, LEDGER_FILE, load_ledger
from shared.data_dirs import BACKTEST_DATA_DIR

MAX_FAILED_SHARE = 0.2   # as backtest.tools.fetch_universe: a technical limit, no trading value


def _report(data: Path, session: str, state: str, stopped: str | None, now: datetime) -> dict:
    report = coverage.session_report(load_ledger(data / "minute_history" / LEDGER_FILE), session, state=state, stopped=stopped,
                                     at=now.isoformat(timespec="seconds"))
    coverage.write_session_report(data, report)
    return report


async def run(data: Path, session: str, *, max_reads: int | None = None, runs: Path | None = None, client_factory=None,
              clock=None) -> dict:
    """The backfill's summary plus its ``report``. A session before T-3187's span is not asked: no read, no report. Raises
    KiteSessionInvalid or httpx's connection errors with the ledger and the report saved."""
    clock = clock or (lambda: datetime.now(IST))
    day = date.fromisoformat(session)
    if day < BACKFILL_FIRST:
        return {"read": 0, "failed": 0, "stopped": None, "asked": 0, "report": None}
    try:
        out = await archive.backfill(data, "both", day, day, runs=runs, client_factory=client_factory, clock=clock, max_reads=max_reads)
    except KiteSessionInvalid:
        _report(data, session, coverage.WAITING_LOGIN, None, clock())
        raise
    except httpx.TransportError as exc:
        _report(data, session, coverage.WAITING, f"market-data did not answer ({type(exc).__name__})", clock())
        raise
    state = coverage.WAITING if out["stopped"] else coverage.COMPLETE
    return {**out, "report": _report(data, session, state, out["stopped"], clock())}


def main(argv=None) -> int:  # pragma: no cover - process entry; run() carries the logic
    from backtest.sandbox.day_runs import runs_dir
    from shared.contracts.batch_result import report
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--session", required=True)
    parser.add_argument("--max-reads", type=int, required=True)
    args = parser.parse_args(argv)
    try:
        out = asyncio.run(run(Path(BACKTEST_DATA_DIR), args.session, max_reads=args.max_reads, runs=runs_dir()))
    except KiteSessionInvalid as exc:
        exit_session_invalid(exc)
    except httpx.TransportError as exc:
        print(f"market-data not reachable (http://market-data:8004): {type(exc).__name__}: {exc}", file=sys.stderr, flush=True)
        return 1
    detail = (out["report"] or {}).get("plain") or f"{args.session}: before the backfill's span, nothing asked"
    report(out["read"], out["read"], 0 if not out["stopped"] else None, detail=detail, deferred=bool(out["stopped"]))
    print(detail, flush=True)
    if out["failed"] > MAX_FAILED_SHARE * max(1, out["read"]):
        print(f"FAILED: {out['failed']} of {out['read']} reads refused or failed", file=sys.stderr, flush=True)
        return 1
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())

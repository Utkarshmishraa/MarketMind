"""T-2284: the command line of the morning job that stores NSE Clearing's MWPL levels in decisions (T-4131: the
controller layer; the rules are market_events.mwpl_service).

    python -m market_events.combined_oi --previous-session      # batches.yaml loop.combined_oi_slots_ist (mornings)
    python -m market_events.combined_oi --session YYYY-MM-DD    # one session by hand

Exit codes: 0 stored, already stored or nothing to do; 1 the file or the push failed (the next slot tries again);
2 configuration missing or a day is unverified.
"""
from __future__ import annotations

import argparse
import sys
from datetime import date, datetime

from market_events.dto import IST
from market_events.mwpl_service import SOURCE, morning, run
from market_events.repository import load_config   # the controller's one repository read: which config runs


def main(argv: list[str] | None = None) -> int:
    """Run the job for the previous session or one given session; the exit code is the module docstring's."""
    parser = argparse.ArgumentParser(description="Store NSE Clearing's MWPL levels (T-2284)")
    which = parser.add_mutually_exclusive_group(required=True)
    which.add_argument("--previous-session", action="store_true", help="the last verified session before today (IST)")
    which.add_argument("--session", type=date.fromisoformat, help="one session date YYYY-MM-DD")
    args = parser.parse_args(argv)
    try:
        config = load_config()
    except (OSError, ValueError) as exc:
        print(f"config error: {exc}", file=sys.stderr)
        return 2
    from shared.observability.client import configure
    telemetry = configure("MARKET_EVENTS")
    try:
        if args.previous_session:
            code, outcome = morning(config, datetime.now(IST).date())
        else:
            code, outcome = run(config, args.session)
    finally:
        telemetry.close()
    print(f"{SOURCE}: {outcome['status']} ({outcome.get('reason') or outcome.get('rows')})")
    return code


if __name__ == "__main__":
    sys.exit(main())

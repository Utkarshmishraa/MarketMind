"""Market event calendar command line (T-012; T-4131: the controller layer).

    python -m market_events.cli download [--source nse_fo_ban ...] [--no-push] [--no-cache] [--scheduled-retry]
    python -m market_events.cli status
    python -m market_events.cli list --from 2026-10-05 --to 2026-10-20 [--symbol RELIANCE] [--as-of ISO]

The controller only parses the command, calls one service function and prints its answer: the rules are in
market_events.service, the files in market_events.repository, the shapes in market_events.dto.

Exit codes: 0 every enabled source OK; 2 one or more sources UNAVAILABLE (last good file kept) or the ban
list could not be pushed to the Orchestrator; 1 configuration error.
"""
from __future__ import annotations

import argparse
import json
import sys

from market_events.dto import SourceResult
from market_events.repository import load_config   # the controller's one repository read: which config runs
from market_events.service import SOURCE_ORDER, download, exit_code, is_advisory, list_events, source_status


def summary_line(name: str, result: SourceResult) -> str:
    """One CLI line per source. T-893: the constituents source stores a list, not events, so it reports its row
    count (\"50 constituents\") instead of a misleading \"0 fetched, 0 stored\"."""
    if result.get("error"):
        detail = result["error"]
    elif "constituents" in result:
        detail = f"{result['constituents']} constituents, fetched {result.get('fetched_on') or '?'}"
    else:
        detail = f"{result['fetched']} fetched, {result['stored']} stored"
    return f"{name}: {result['status']} ({detail})" + (f" push_error={result['push_error']}" if result.get("push_error") else "")


def main(argv: list[str] | None = None) -> int:
    """Run one command; the exit code is the module docstring's."""
    parser = argparse.ArgumentParser(description="Scheduled market event calendar (T-012)")
    sub = parser.add_subparsers(dest="command", required=True)
    dl = sub.add_parser("download", help="download every enabled source")
    dl.add_argument("--source", action="append", choices=SOURCE_ORDER, help="limit to these sources")
    dl.add_argument("--no-push", action="store_true", help="do not push the ban list to the ideas service")
    dl.add_argument("--no-cache", action="store_true", help="ignore cached HTTP bodies")
    dl.add_argument("--scheduled-retry", action="store_true",
                    help="scheduled mode (batches.yaml loop.ban_list_slots_ist): skip non-trading days and an already loaded list; exit 0 even "
                         "when NSE is unreachable (the incident is raised by batch health)")
    sub.add_parser("status", help="per-source status of the stored files")
    ls = sub.add_parser("list", help="events between two dates")
    ls.add_argument("--from", dest="start", required=True)
    ls.add_argument("--to", dest="end", required=True)
    ls.add_argument("--symbol", action="append")
    ls.add_argument("--as-of", dest="as_of")
    args = parser.parse_args(argv)
    try:
        config = load_config()
    except (OSError, ValueError) as exc:
        print(f"config error: {exc}", file=sys.stderr)
        return 1
    if args.command == "status":
        print(json.dumps(source_status(config), indent=1))
        return 0
    if args.command == "list":
        rows = list_events(config, args.start, args.end, args.symbol, args.as_of)
        print(json.dumps(rows, indent=1, ensure_ascii=False))
        return 0
    from shared.observability.client import configure
    telemetry = configure("MARKET_EVENTS")
    try:
        if args.scheduled_retry:
            from market_events.ban_retry import skip_reason
            skip = skip_reason(config)
            if skip:
                print(f"nse_fo_ban: SKIPPED ({skip})")
                return 0
        results = download(config, only=args.source, push=not args.no_push, use_cache=not args.no_cache,
                           ban_slot=args.scheduled_retry, trigger="TIMER" if args.scheduled_retry else "BATCH")
    finally:
        telemetry.close()
    for name, result in results.items():
        print(summary_line(name, result))
    advisory = is_advisory()
    if advisory and any(r["status"] != "OK" for r in results.values()):
        print("WARNING (advisory job): " + "; ".join(f"{n}: {r['error']}" for n, r in results.items()
                                                      if r["status"] != "OK"))
    return 0 if args.scheduled_retry else exit_code(results, advisory)


if __name__ == "__main__":
    sys.exit(main())

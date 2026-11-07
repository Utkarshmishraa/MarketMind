"""T-3187: how much of the never-recorded 1-minute data Kite history gave back, from the backfill's ledger (no Kite call).

    python -m backtest.tools.backfill_coverage --out <file> [--data <data folder>]

Per session and class: asked, returned, full minutes, partial, none, and for a symbol with none why (Kite returned
empty, unknown instrument, refused). A partial session is not by itself a loss: Kite publishes no candle for a minute
with no trade, so a thinly traded stock stays partial however often it is read.

The after-close chain's job (backtest.tools.session_backfill) writes ``session_report`` beside the capture check, as
``reconcile/backfill_coverage-<session>.json``; System > Data shows its ``plain`` line (ideas/data_collection.py).
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from datetime import date
from pathlib import Path

from backtest.tools.fetch_minute_history import LEDGER_FILE, NON_FNO, OPTIONS, RETRY_OUTCOMES, load_ledger
from shared.data_dirs import BACKTEST_DATA_DIR

REPORT_PREFIX = "backfill_coverage-"
COMPLETE, WAITING, WAITING_LOGIN = "COMPLETE", "WAITING", "WAITING_LOGIN"
LABELS = {NON_FNO: "Stocks without derivatives", OPTIONS: "Option contracts"}
NOT_RECOVERABLE = (
    "What Kite history cannot give back",
    "- Bid and ask quotes: a historical record holds only Timestamp, Open, High, Low, Close, Volume, OI. The replay's "
    "quote gaps stay gaps.",
    "- Expired contracts: \"It is not possible to retrieve instrument_tokens for expired contracts from the API\"; the "
    "exchange flushes them at each expiry (Kite Connect 3, Historical candle data, "
    "https://kite.trade/docs/connect/v3/historical/, retrieved 2026-11-07). A Kite forum reply says expired option "
    "instruments have no historical data (secondary: https://kite.trade/forum/discussion/15733/historical-options-data, "
    "retrieved 2026-11-07). They are listed below as UNKNOWN_INSTRUMENT and were not read.",
)


def session_table(rows: list[dict]) -> dict[str, dict]:
    """session -> {"asked", "returned", "full", "partial", "none"} of one class's ledger rows."""
    table: dict[str, Counter] = {}
    for row in rows:
        for session, count in (row.get("sessions") or {}).items():
            line = table.setdefault(session, Counter())
            line["asked"] += 1
            line["returned"] += bool(count.get("returned"))
            line[{"FULL": "full", "PARTIAL": "partial", "STREAM": "stream"}.get(count.get("state"), "none")] += 1
    return {s: dict(table[s]) for s in sorted(table)}


def none_reasons(rows: list[dict]) -> dict[str, list[str]]:
    """Why -> "SYMBOL session" for every asked session left with no minutes."""
    out: dict[str, list[str]] = {}
    for row in rows:
        for session, count in sorted((row.get("sessions") or {}).items()):
            if count.get("state") == "NONE":
                out.setdefault(str(count.get("why") or "UNKNOWN"), []).append(f"{row.get('symbol')} {session}")
    return out


def _class_words(name: str, line: dict) -> str:
    have = line.get("full", 0) + line.get("partial", 0) + line.get("stream", 0)
    return (f"{name} {have} of {line.get('asked', 0)} have minutes ({line.get('full', 0)} full, {line.get('partial', 0)} partial, "
            f"{line.get('stream', 0)} complete on the stream)")


def session_report(ledger: dict, session: str, *, state: str, stopped: str | None, at: str) -> dict:
    """One session's coverage for the Data page and the chain, from the ledger, so a resumed run counts its earlier reads
    too. No Kite call."""
    rows = [r for r in (ledger.get("rows") or {}).values() if session in (r.get("sessions") or {})]
    only = {cls: session_table([{**r, "sessions": {session: r["sessions"][session]}} for r in rows if r.get("cls") == cls]).get(session, {})
            for cls in (NON_FNO, OPTIONS)}
    failed = sum(str(r["sessions"][session].get("why") or "").startswith(RETRY_OUTCOMES) for r in rows)
    reads = sum(r["sessions"][session].get("returned") is not None for r in rows)
    day = date.fromisoformat(session)
    words = [_class_words(plain, only[cls])
             for cls, plain in ((NON_FNO, "stocks without derivatives"), (OPTIONS, "option contracts")) if only[cls]]
    plain = f"{day:%a} {day.day} {day:%b} minute backfill from Kite: {'; '.join(words) or 'nothing to read'}; {reads} Kite reads."
    if failed:
        plain += f" {failed} refused or failed."
    if state == WAITING_LOGIN:
        plain += " Waiting for the Kite login; it carries on by itself after the next login."
    elif state == WAITING:
        plain += f" Stopped: {stopped}; the next pass carries on."
    return {"schema": "mm.backfill_coverage.v1", "session": session, "state": state, "reads": reads, "failed": failed,
            "classes": only, "stopped": stopped, "source": ledger.get("source", "KITE_HISTORICAL"), "at": at, "plain": plain}


def write_session_report(data: Path, report: dict) -> None:
    folder = data / "reconcile"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{REPORT_PREFIX}{report['session']}.json"
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(report), encoding="utf-8")
    tmp.replace(path)


def render(ledger: dict) -> str:
    rows = list((ledger.get("rows") or {}).values())
    lines = [f"MarketMind backfill coverage: 1-minute bars recovered from Kite history (source {ledger.get('source', 'KITE_HISTORICAL')}), "
             f"span {ledger.get('first', '-')} to {ledger.get('last', '-')}. Read from {LEDGER_FILE}; no Kite call.",
             "asked = symbols asked for that session; returned = Kite gave at least one candle in this run; full = every "
             "minute of the session stored; partial = some; stream = complete on the live stream, not read; none = no "
             "minute stored.", ""]
    if not rows:
        lines += ["Nothing asked yet: the backfill has not run.", ""]
    for cls in (NON_FNO, OPTIONS):
        own = [r for r in rows if r.get("cls") == cls]
        if not own:
            continue
        outcomes = Counter(str(r.get("outcome")) for r in own)
        lines += [f"== {LABELS[cls]}: {len(own)} symbols ({', '.join(f'{k} {v}' for k, v in sorted(outcomes.items()))})",
                  f"  {'session':<12}{'asked':>7}{'returned':>10}{'full':>7}{'partial':>9}{'stream':>8}{'none':>7}"]
        for session, c in session_table(own).items():
            lines.append(f"  {session:<12}{c.get('asked', 0):>7}{c.get('returned', 0):>10}{c.get('full', 0):>7}"
                         f"{c.get('partial', 0):>9}{c.get('stream', 0):>8}{c.get('none', 0):>7}")
        reasons = none_reasons(own)
        if reasons:
            lines.append("  Sessions with no minutes, why:")
            for why, items in sorted(reasons.items()):
                lines.append(f"    {why}: {len(items)}: {', '.join(items[:40])}{' ...' if len(items) > 40 else ''}")
        lines.append("")
    lines += [*NOT_RECOVERABLE, ""]
    return "\n".join(lines).rstrip() + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", required=True, help="the report file")
    parser.add_argument("--data", help="data folder (default: the replay's)")
    args = parser.parse_args(argv)
    data = Path(args.data) if args.data else BACKTEST_DATA_DIR
    try:
        ledger = load_ledger(data / "minute_history" / LEDGER_FILE)
    except (OSError, ValueError) as exc:
        print(f"ledger not read: {type(exc).__name__}", file=sys.stderr)
        return 1
    text = render(ledger)
    Path(args.out).write_text(text, encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())

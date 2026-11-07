"""T-3187: how much of the never-recorded 1-minute data Kite history gave back, from the backfill's ledger (no Kite call).

    python -m backtest.tools.backfill_coverage --out <file> [--data <data folder>]

Per session and class: asked, returned, full minutes, partial, none, and for a symbol with none why (Kite returned
empty, unknown instrument, refused). A partial session is not by itself a loss: Kite publishes no candle for a minute
with no trade, so a thinly traded stock stays partial however often it is read.
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

from backtest.tools.fetch_minute_history import LEDGER_FILE, NON_FNO, OPTIONS, load_ledger
from shared.contracts.kite_history import history_reads_per_second
from shared.data_dirs import BACKTEST_DATA_DIR

EVENING_BUDGET_READS = 750   # the owner's brief of 7 Nov: about 750 Kite reads in the evening chain; a planning figure
NIGHTLY_F_AND_O_READS = 242  # minute_history's own reads on 6 Nov: 220 stocks + 22 indices, one read per symbol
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
            line[{"FULL": "full", "PARTIAL": "partial"}.get(count.get("state"), "none")] += 1
    return {s: dict(table[s]) for s in sorted(table)}


def none_reasons(rows: list[dict]) -> dict[str, list[str]]:
    """Why -> "SYMBOL session" for every asked session left with no minutes."""
    out: dict[str, list[str]] = {}
    for row in rows:
        for session, count in sorted((row.get("sessions") or {}).items()):
            if count.get("state") == "NONE":
                out.setdefault(str(count.get("why") or "UNKNOWN"), []).append(f"{row.get('symbol')} {session}")
    return out


def nightly_section(stocks: int) -> list[str]:
    """Whether the nightly job should keep doing this: reads a night against the evening budget."""
    total = NIGHTLY_F_AND_O_READS + stocks
    return ["Should the nightly minute_history job also read these stocks?",
            f"- One read per stock per night: {stocks} reads, {stocks / history_reads_per_second() / 60:.1f} minutes at the budget. "
            f"With the job's own {NIGHTLY_F_AND_O_READS} reads that is {total} against the evening budget of about "
            f"{EVENING_BUDGET_READS}, before session_options, traded_contracts and the rest of the chain.",
            "- Recommendation: do not add them all to the nightly job. The stream-only stocks (T-3050) are built to record "
            "these bars live, though the 7 Nov capture audit found none stored (asked 0, stored 0, 30 Oct - 6 Nov). Fix "
            "that first; then read from Kite only the stocks whose stream bars for the session are missing or short. Until "
            "then, run this tool by hand after the chain, with --from and --to set to the session."]


def render(ledger: dict) -> str:
    rows = list((ledger.get("rows") or {}).values())
    lines = [f"MarketMind backfill coverage: 1-minute bars recovered from Kite history (source {ledger.get('source', 'KITE_HISTORICAL')}), "
             f"span {ledger.get('first', '-')} to {ledger.get('last', '-')}. Read from {LEDGER_FILE}; no Kite call.",
             "asked = symbols asked for that session; returned = Kite gave at least one candle in this run; full = every "
             "minute of the session stored; partial = some; none = no minute stored.", ""]
    if not rows:
        lines += ["Nothing asked yet: the backfill has not run.", ""]
    for cls in (NON_FNO, OPTIONS):
        own = [r for r in rows if r.get("cls") == cls]
        if not own:
            continue
        outcomes = Counter(str(r.get("outcome")) for r in own)
        lines += [f"== {LABELS[cls]}: {len(own)} symbols ({', '.join(f'{k} {v}' for k, v in sorted(outcomes.items()))})",
                  f"  {'session':<12}{'asked':>7}{'returned':>10}{'full':>7}{'partial':>9}{'none':>7}"]
        for session, c in session_table(own).items():
            lines.append(f"  {session:<12}{c.get('asked', 0):>7}{c.get('returned', 0):>10}{c.get('full', 0):>7}"
                         f"{c.get('partial', 0):>9}{c.get('none', 0):>7}")
        reasons = none_reasons(own)
        if reasons:
            lines.append("  Sessions with no minutes, why:")
            for why, items in sorted(reasons.items()):
                lines.append(f"    {why}: {len(items)}: {', '.join(items[:40])}{' ...' if len(items) > 40 else ''}")
        lines.append("")
    lines += [*NOT_RECOVERABLE, ""]
    stocks = sum(r.get("cls") == NON_FNO for r in rows)
    if stocks:
        lines += nightly_section(stocks)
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

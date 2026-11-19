"""T-3737 (committee D-6): one measured data-quality row per index root per session, read from STORED bars only.

    python -m data_quality.root_sla --session 2026-11-18            (reads the bar store, writes <data>/reconcile/sla-<session>.json)

For every index root MarketMind follows (shared.contracts.kite_names.INDEX_SPOT_NAMES) the row says, from the engine's
stored 1-minute bars of the session:

- index: the minutes the spot index holds against the session's own minutes (shared.session, INDEX window), the first bar's
  minute and how late it was after the open (T-3696: SENSEX / BANKEX first bars arrived late);
- options: the root's stored contracts and, per contract, the minutes it holds between its first and its last stored bar
  (a contract is held only while it is leased and no lease log exists, so a hole INSIDE its own span is a missing minute and
  the minutes before and after are never judged: reconcile_day.capture_check's rule);
- integrity: bars that fail the one candle check (validate.candle_quality: impossible OHLC, non-positive price, a minute
  outside the F&O window, a stamp off the minute) and repeated minutes, counted with the first examples.

It is a MEASUREMENT: no target is set (the owner sets the SLA after five sessions of rows, T-3737), so there is no PASS or
FAIL here, only numbers. Quote freshness and chain age need the live feed and are not in stored bars: not measured here, said so.
A BSE root is read against the NSE session minutes because the BSE derivatives hours are not yet taken from a BSE notice
(T-3543); its row says that. Nothing is written but the one report file; no Kite call, no network, the collector is not touched.
"""
from __future__ import annotations

import argparse
import json
import os
import re
from datetime import date
from pathlib import Path

import shared.session
from data_quality.reconcile_day import DATA, session_grid
from data_quality.validate import candle_quality
from shared.contracts.kite_names import INDEX_EXCHANGE, INDEX_SPOT_NAMES

SCHEMA = "mm.root_sla.v1"
OPTION = re.compile(r"\d(CE|PE)$")
EXAMPLES = 3
NOT_MEASURED = "quote freshness and chain age need the live feed; they are not in stored bars"


def root_of(symbol: str, roots=tuple(INDEX_SPOT_NAMES)) -> str | None:
    """The index root an option contract belongs to: the longest root the name starts with, followed by its expiry digits
    ("NIFTYNXT5026NOV70000CE" -> NIFTYNXT50, never NIFTY); None for anything that is not one of the roots' option contracts."""
    name = str(symbol or "").upper()
    if not OPTION.search(name):
        return None
    for root in sorted(roots, key=len, reverse=True):
        if name.startswith(root) and name[len(root):][:1].isdigit():
            return root
    return None


def _first_delay(held: set[str], grid: set[str]) -> tuple[str | None, int | None]:
    if not held or not grid:
        return None, None
    first = min(held)
    return first, _minute(first) - _minute(min(grid))


def _minute(hhmm: str) -> int:
    return int(hhmm[:2]) * 60 + int(hhmm[3:5])


def index_row(held: set[str], grid: set[str]) -> dict:
    """The spot index's minutes against the session's own: stored inside the session, missing, the first bar and its delay."""
    inside = held & grid
    first, delay = _first_delay(held, grid)
    return {"expected": len(grid), "stored": len(inside), "missing": len(grid - held),
            "complete_pct": round(100 * len(inside) / len(grid), 2) if grid else None,
            "first_bar": first, "first_bar_delay_min": delay}


def options_row(contracts: dict[str, set[str]], grid: set[str]) -> dict:
    """The root's contracts: minutes held against the minutes of each contract's own first-to-last span, inside the F&O window."""
    held_total = span_total = with_gaps = 0
    worst: list[dict] = []
    for name, minutes in sorted(contracts.items()):
        inside = sorted(m for m in minutes if m in grid)
        if not inside:
            continue
        span = [m for m in sorted(grid) if inside[0] <= m <= inside[-1]]
        missing = [m for m in span if m not in minutes]
        held_total += len(span) - len(missing)
        span_total += len(span)
        if missing:
            with_gaps += 1
            worst.append({"contract": name, "missing": len(missing), "first_missing": missing[0]})
    worst.sort(key=lambda w: (-w["missing"], w["contract"]))
    return {"contracts": len(contracts), "contracts_with_gaps": with_gaps, "minutes_in_spans": span_total,
            "minutes_missing_in_spans": span_total - held_total,
            "complete_pct": round(100 * held_total / span_total, 2) if span_total else None, "worst": worst[:EXAMPLES]}


def integrity_row(series: dict[str, list], window) -> dict:
    """validate.candle_quality over every stored bar of ``series`` ({symbol: bars}) with the session ``window`` (open, close);
    repeated minutes counted apart. Reasons are counted by their first words so the report stays short."""
    bars = duplicates = suspect = 0
    reasons: dict[str, int] = {}
    examples: list[dict] = []
    for symbol, rows in sorted(series.items()):
        stamps = [b.ts_open.strftime("%H:%M") for b in rows]
        duplicates += len(stamps) - len(set(stamps))
        for b in rows:
            bars += 1
            q = candle_quality(b.ts_open, b.o, b.h, b.l, b.c, b.v, interval_minutes=1, session_window=window)
            if q.state == "VALID":
                continue
            suspect += 1
            for reason in q.reasons:
                key = re.sub(r"[\d.]+", "#", reason.split("(")[0]).strip()
                reasons[key] = reasons.get(key, 0) + 1
            if len(examples) < EXAMPLES:
                examples.append({"symbol": symbol, "minute": b.ts_open.strftime("%H:%M"), "reasons": list(q.reasons)})
    return {"bars": bars, "suspect_bars": suspect, "repeated_minutes": duplicates, "reasons": dict(sorted(reasons.items())),
            "examples": examples}


def _plain(root: str, row: dict) -> str:
    idx, opt = row["index"], row["options"]
    spot = ("no index bars stored" if not idx["stored"] else
            f"index {idx['stored']}/{idx['expected']} minutes, first bar {idx['first_bar']} ({idx['first_bar_delay_min']} min after the open)")
    chain = ("no option contracts stored" if not opt["contracts"] else
             f"{opt['contracts']} option contracts, {opt['complete_pct']}% of their own spans held")
    bad = row["integrity"]["suspect_bars"] + row["integrity"]["repeated_minutes"]
    return f"{root}: {spot}; {chain}; {bad} bars failing the candle check"


def build(session: date, store_root: Path, *, schedule=None, roots=None) -> dict:
    """The session's per-root rows from the bar store at ``store_root`` (read only)."""
    from collector.store import ParquetStore, safe_symbol
    store = ParquetStore(store_root)
    sched = schedule or shared.session.load()
    roots = tuple(roots or INDEX_SPOT_NAMES)
    stored = sorted(p.parent.name.removeprefix("symbol=")
                    for p in Path(store_root, "bars_1m").glob(f"symbol=*/date={session}"))
    contracts: dict[str, dict[str, list]] = {r: {} for r in roots}
    for name in stored:
        root = root_of(name, roots)
        if root:
            contracts[root][name] = store.read_bars(name, session)
    index_grid, fo_grid = session_grid(session, "INDEX", sched), session_grid(session, "FO", sched)
    window_fo = sched.window(session, "FO", any_day=True)
    window_idx = sched.window(session, "INDEX", any_day=True)
    rows = {}
    for root in roots:
        spot = safe_symbol(INDEX_SPOT_NAMES[root])
        spot_bars = {spot: store.read_bars(spot, session)} if spot in stored else {}
        held = {b.ts_open.strftime("%H:%M") for rows_ in spot_bars.values() for b in rows_}
        integrity = [integrity_row(spot_bars, window_idx), integrity_row(contracts[root], window_fo)]
        row = {"index": index_row(held, index_grid),
               "options": options_row({n: {b.ts_open.strftime("%H:%M") for b in bs} for n, bs in contracts[root].items()},
                                      fo_grid),
               "integrity": {"bars": sum(i["bars"] for i in integrity), "suspect_bars": sum(i["suspect_bars"] for i in integrity),
                             "repeated_minutes": sum(i["repeated_minutes"] for i in integrity),
                             "examples": [e for i in integrity for e in i["examples"]][:EXAMPLES]}}
        if INDEX_EXCHANGE.get(root) == "BSE":
            row["grid_note"] = "read against the NSE session minutes: BSE derivatives hours are not yet taken from a BSE notice (T-3543)"
        row["plain"] = _plain(root, row)
        rows[root] = row
    return {"schema": SCHEMA, "session": session.isoformat(), "status": "UNCALIBRATED",
            "note": "a measurement, no target is set; " + NOT_MEASURED, "roots": rows,
            "plain": [r["plain"] for r in rows.values()]}


def write(report: dict, out_dir: Path) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"sla-{report['session']}.json"
    path.write_text(json.dumps(report, indent=1), encoding="utf-8", newline="\n")
    return path


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--session", required=True, type=date.fromisoformat)
    ap.add_argument("--store-root", default=os.getenv("MIA_SIGNAL_DATA_DIR") or str(DATA / "market_minds"))
    ap.add_argument("--out-dir", default=str(DATA / "reconcile"))
    args = ap.parse_args(argv)
    if not Path(args.store_root, "bars_1m").is_dir():
        print(f"no bar store at {args.store_root}")
        return 2
    report = build(args.session, Path(args.store_root))
    print("\n".join(report["plain"]))
    print(write(report, Path(args.out_dir)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

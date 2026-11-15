"""T-3429: the NSE F&O corporate-action adjustment days of every stock, read from NSE's own daily F&O bhavcopy files, written
to the committed ``core/config/fo_adjustment_days.json`` that the continuous-futures reader checks its detected split / bonus
days against (``backtest.core.nse_adjustments``).

Primary source: NSE's daily F&O bhavcopy (``backtest.tools.fo_bhavcopy.SOURCES``, one file per session). On a corporate
action's ex-date NSE adjusts every open stock option and future of the stock (strike, lot and price adjusted by the action's
factor), so the day's option strike ladder of an expiry already listed the session before is replaced: almost none of the
old strikes is still listed. A normal session only adds strikes, so nearly all old ones stay. A day whose best-listed common
expiry keeps fewer than ``ADJUSTED_OVERLAP`` of the previous session's strikes is an adjustment day; its factor estimate is
the median old strike over the median new strike (strikes added the same day blur it: an ESTIMATE, not NSE's factor).

Also written: each stock's F&O spans (consecutive inbox sessions with a stock-futures row), so a detected day outside them
is UNKNOWN (no NSE record read), never "not a corporate action". Research only: no Kite, no network, read-only on the inbox.

    python -m backtest.tools.fo_adjustment_days --dir local-data/bhavcopy-inbox/fo --out core/config/fo_adjustment_days.json
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import sys
import zipfile
from datetime import date
from pathlib import Path
from statistics import median

from backtest.tools.fo_bhavcopy import FORMATS, SOURCES, UDIFF_TYPES, bhavcopy_files, file_url, number, trade_day

ADJUSTED_OVERLAP = 0.5   # share of the previous session's strikes still listed; measured split in the build's own output
MIN_STRIKES = 4          # an expiry with fewer listed strikes the session before says nothing

Ladder = dict[str, dict[str, set[float]]]   # symbol -> expiry -> option strikes


def read_day(path: Path) -> tuple[date, Ladder, set[str]]:
    """(session, option strike ladders of the stocks, stocks with a futures row) of one F&O bhavcopy file."""
    with zipfile.ZipFile(path) as zf:
        name = next(n for n in zf.namelist() if n.lower().endswith(".csv"))
        text = zf.read(name).decode("utf-8-sig")
    reader = csv.reader(io.StringIO(text))
    header = [h.strip() for h in next(reader)]
    fmt_name = "UDIFF" if "TckrSymb" in header else "LEGACY"
    fmt = FORMATS[fmt_name]
    col = {k: header.index(fmt[k]) for k in ("date", "instrument", "symbol", "expiry", "strike")}
    ladders: Ladder = {}
    futures: set[str] = set()
    day = None
    for row in reader:
        if len(row) <= max(col.values()):
            continue
        kind = row[col["instrument"]].strip().upper()
        kind = UDIFF_TYPES.get(kind, kind) if fmt_name == "UDIFF" else kind
        if kind not in ("OPTSTK", "FUTSTK"):
            continue
        symbol = row[col["symbol"]].strip().upper()
        day = day or trade_day(row[col["date"]])
        if kind == "FUTSTK":
            futures.add(symbol)
            continue
        strike = number(row[col["strike"]])
        if strike is not None:
            ladders.setdefault(symbol, {}).setdefault(row[col["expiry"]].strip(), set()).add(round(strike, 2))
    if day is None:
        raise ValueError(f"{path.name}: no stock F&O row")
    return day, ladders, futures


def compare(prev: Ladder, cur: Ladder) -> dict[str, dict]:
    """Per stock listed both sessions: {overlap, strikes_before, factor_estimate} of its common expiry with the most strikes
    the session before. Pure."""
    out = {}
    for symbol, before in prev.items():
        after = cur.get(symbol) or {}
        common = [e for e in before if e in after and len(before[e]) >= MIN_STRIKES]
        if not common:
            continue
        e = max(common, key=lambda x: len(before[x]))
        old, new = before[e], after[e]
        out[symbol] = {"expiry": e, "overlap": round(len(old & new) / len(old), 4), "strikes_before": len(old),
                       "factor_estimate": round(median(old) / median(new), 4) if new and median(new) else None}
    return out


def spans_add(spans: dict[str, list[list[str]]], prev_day: str | None, day: str, present: set[str]) -> None:
    """Extend each present stock's last span when it was present the previous inbox session, else open a new one."""
    for s in present:
        rows = spans.setdefault(s, [])
        if rows and prev_day is not None and rows[-1][1] == prev_day:
            rows[-1][1] = day
        else:
            rows.append([day, day])


def build(files: list[Path], *, progress=None) -> dict:
    """The committed record: adjustment days per stock, each stock's F&O spans, the inbox span and the overlap spread."""
    days: dict[str, list[dict]] = {}
    spans: dict[str, list[list[str]]] = {}
    buckets = [0] * 10
    prev_day, prev_ladder = None, None
    first = last = None
    for n, path in enumerate(sorted(files, key=lambda p: read_day_key(p))):
        day, ladder, futures = read_day(path)
        iso = day.isoformat()
        first = first or iso
        last = iso
        if prev_ladder is not None:
            for symbol, c in compare(prev_ladder, ladder).items():
                buckets[min(9, int(c["overlap"] * 10))] += 1
                if c["overlap"] < ADJUSTED_OVERLAP:
                    days.setdefault(symbol, []).append({"day": iso, "previous_session": prev_day, **c,
                                                        "source": file_url(day)[1]})
        spans_add(spans, prev_day, iso, futures)
        prev_day, prev_ladder = iso, ladder
        if progress and n % 100 == 0:
            progress(f"{n} files, {iso}")
    return {"title": "NSE F&O corporate-action adjustment days per stock (strike ladder replaced on the ex-date), T-3429",
            "method": f"a day whose most-listed common stock-option expiry keeps fewer than {ADJUSTED_OVERLAP:.0%} of the "
                      f"previous session's strikes (expiries with at least {MIN_STRIKES} strikes); factor_estimate = median "
                      "old strike / median new strike (ESTIMATE)",
            "sources": {k: SOURCES[k] for k in ("page", "LEGACY", "UDIFF")},
            "circulars": "NSE's per-action F&O adjustment circulars were not read; each day cites its bhavcopy file",
            "inbox": {"first": first, "last": last, "files": len(files)},
            "overlap_spread": {f"{i / 10:.1f}-{(i + 1) / 10:.1f}": c for i, c in enumerate(buckets)},
            "days": {s: days[s] for s in sorted(days)},
            "spans": {s: spans[s] for s in sorted(spans)}}


def read_day_key(path: Path) -> date:
    """The session of a bhavcopy file from its NSE name (legacy fo01FEB2018bhav, UDiFF ..._20240708_F_0000)."""
    name = path.name
    if name.startswith("fo"):
        return trade_day(f"{name[2:4]}-{name[4:7]}-{name[7:11]}")
    return date.fromisoformat(f"{name[22:26]}-{name[26:28]}-{name[28:30]}")


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--dir", required=True, help="the F&O bhavcopy inbox (fo files)")
    p.add_argument("--out", required=True, help="the JSON record to write")
    a = p.parse_args(argv)
    files = [f for f in bhavcopy_files(Path(a.dir)) if f.name.lower().endswith(".zip")]
    if not files:
        print("no F&O bhavcopy file in the inbox", file=sys.stderr)
        return 2
    record = build(files, progress=lambda m: print(m, flush=True))
    Path(a.out).write_text(json.dumps(record, indent=1) + "\n", encoding="utf-8")
    print(f"{sum(len(v) for v in record['days'].values())} adjustment days in {len(record['days'])} stocks, "
          f"{record['inbox']['first']}..{record['inbox']['last']}; spread {record['overlap_spread']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

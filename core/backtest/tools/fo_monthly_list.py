"""T-2756: the F&O stock list per date from NSE UDiFF F&O bhavcopy files the owner downloaded by hand.

A file names every contract of its trade date; a stock with a stock future (STF) or stock option (STO) row was
derivatives-eligible that day. Only the symbols are kept, one sorted list per file date, in a small committed file
(``core/backtest/data/fo_list_monthly.json``), because nothing here may copy into the replay volume. The files are data:
each symbol is checked against the NSE symbol shape and nothing in them is run. Read-only on the inbox.

The list is a monthly SAMPLE of a list that changes on circular dates (see ``RULE_SOURCES``), so a join or an exit can
be up to about a month off; the backtest labels those trades FO_LIST_MONTHLY (``engine.fo_member``).

    python -m backtest.tools.fo_monthly_list --dir <folder of BhavCopy_NSE_FO_*.csv.zip> [--out <file>]
"""
from __future__ import annotations

import argparse
import json
import re
from datetime import date
from pathlib import Path

from backtest.core import FO_LIST_MONTHLY
from backtest.tools.fo_bhavcopy_iv import read_rows

STOCK_TYPES = ("STF", "STO")   # UDiFF FinInstrmTp of a stock future / stock option
SYMBOL = re.compile(r"[A-Z0-9&-]{1,30}")
DEFAULT_OUT = Path(__file__).resolve().parents[1] / "data" / "fo_list_monthly.json"
RETRIEVED = "2026-11-06"
SOURCE = {"title": "NSE UDiFF F&O bhavcopy, BhavCopy_NSE_FO_0_0_0_<YYYYMMDD>_F_0000.csv.zip, as named by NSE; downloaded by "
                   "the owner by hand from NSE's derivatives reports",
          "url": "https://nsearchives.nseindia.com/content/fo/BhavCopy_NSE_FO_0_0_0_YYYYMMDD_F_0000.csv.zip",
          "retrieved": RETRIEVED}
METHOD = ("Symbols with an STF or STO row on the file's trade date, as NSE printed them. The list of date D is in force "
          "from D's open, until the next list: NSE issues the contract file before trading (NSE/FAOP/76899), so that "
          "day's stocks were known at its open; no price or volume of the file is kept or read.")
LABEL = ("Monthly sample, not a daily list: NSE adds and removes stocks on the dates its circulars state, so a mid-month "
         "join or exit can be up to about a month off. A stock on a list but no longer in today's NFO catalogue is not "
         "replayed (counted NOT_EVALUATED).")
RULE_SOURCES = [
    {"url": "https://www.sebi.gov.in/legal/circulars/aug-2024/review-of-eligibility-criteria-for-entry-exit-of-stocks-in-derivatives-segment_86373.html",
     "title": "SEBI/HO/MRD/MRD-PoD-2/P/CIR/2024/116 (30 Aug 2024): Review of eligibility criteria for entry/exit of stocks in "
              "derivatives segment (title, number and date read; its body text was not readable on the page)",
     "retrieved": RETRIEVED},
    {"url": "https://archives.nseindia.com/content/circulars/FAOP70954.pdf",
     "title": "NSE/FAOP/70954 (24 Oct 2025): Exclusion of F&O on CYIENT, HFCL, NCC, TITAGARH: no new expiry months, existing "
              "contracts trade till expiry, no contracts w.e.f. 31 Dec 2025",
     "retrieved": RETRIEVED},
    {"url": "https://archives.nseindia.com/content/circulars/FAOP76899.pdf",
     "title": "NSE/FAOP/76899 (14 Oct 2026): F&O on six securities available w.e.f. 28 Oct 2026, a mid-month date, subject "
              "to the quarter sigma criteria; load the contract file before trading on the effective date",
     "retrieved": RETRIEVED},
]
# The replay's bars and catalogue carry today's name, the old lists the name of their day. Each row read in NSE's circular.
RENAMES = [
    {"old": "TATAMOTORS", "new": "TMPV", "from": "2025-10-24",
     "source": {"url": "https://archives.nseindia.com/content/circulars/FAOP70882.pdf",
                "title": "NSE/FAOP/70882 (17 Oct 2025): Change in Underlying Name & Symbol, TATAMOTORS to TMPV w.e.f. 24 Oct 2025",
                "retrieved": RETRIEVED}},
    {"old": "LTIM", "new": "LTM", "from": "2026-02-27",
     "source": {"url": "https://archives.nseindia.com/content/circulars/CMPT72983.pdf",
                "title": "NCL/CMPT/72983 (25 Feb 2026), citing NSE/FAOP/72935: LTIM carried forward as LTM w.e.f. 27 Feb 2026",
                "retrieved": RETRIEVED}},
    {"old": "ICICIPRULI", "new": "ICICILIFE", "from": "2026-10-23",
     "source": {"url": "https://archives.nseindia.com/content/circulars/CMPT77042.pdf",
                "title": "NCL/CMPT/77042 (21 Oct 2026), citing NSE/FAOP/77013: ICICIPRULI carried forward as ICICILIFE w.e.f. 23 Oct 2026",
                "retrieved": RETRIEVED}},
]


def stock_list(rows: list[dict]) -> tuple[date, list[str]]:
    """(trade date, sorted stock symbols) of one day's rows. More than one trade date, or a row that is not a plain NSE
    symbol, refuses the file."""
    days = {str(r.get("TradDt") or "").strip()[:10] for r in rows}
    if len(days) != 1 or not next(iter(days), ""):
        raise ValueError(f"expected one trade date in a bhavcopy file, found {sorted(days)[:3]}")
    symbols = {str(r.get("TckrSymb") or "").strip() for r in rows if str(r.get("FinInstrmTp") or "").strip() in STOCK_TYPES}
    bad = sorted(s for s in symbols if not SYMBOL.fullmatch(s))
    if bad:
        raise ValueError(f"not NSE symbols: {bad[:3]}")
    return date.fromisoformat(next(iter(days))), sorted(symbols)


def build(files: list[Path]) -> dict:
    lists: dict[str, list[str]] = {}
    for path in files:
        day, symbols = stock_list(read_rows(path))
        if day.isoformat() in lists:
            raise ValueError(f"two files for {day}")
        if not symbols:
            raise ValueError(f"{path.name}: no stock futures or options rows")
        lists[day.isoformat()] = symbols
    return {"schema": 1, "basis": FO_LIST_MONTHLY, "source": SOURCE, "retrieved": RETRIEVED, "method": METHOD, "label": LABEL,
            "rule_sources": RULE_SOURCES, "renames": RENAMES, "lists": dict(sorted(lists.items()))}


def write(payload: dict, path: Path) -> None:
    """One list per line: a new month shows as one line in a diff."""
    head = {k: v for k, v in payload.items() if k != "lists"}
    lines = json.dumps(head, indent=1, ensure_ascii=True)[:-2].rstrip()
    body = ",\n".join(f"  {json.dumps(day)}: {json.dumps(symbols, separators=(',', ':'))}"
                      for day, symbols in payload["lists"].items())
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f'{lines},\n "lists": {{\n{body}\n }}\n}}\n', encoding="utf-8", newline="\n")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dir", required=True, help="folder of NSE UDiFF F&O bhavcopy files")
    parser.add_argument("--out", default=str(DEFAULT_OUT), help="output file (default: the committed list)")
    args = parser.parse_args(argv)
    files = sorted(p for p in Path(args.dir).glob("BhavCopy_NSE_FO_*") if p.suffix in (".zip", ".csv"))
    if not files:
        print(f"no BhavCopy_NSE_FO_* files in {args.dir}")
        return 1
    payload = build(files)
    write(payload, Path(args.out))
    print(json.dumps({"files": len(files), "lists": {d: len(s) for d, s in payload["lists"].items()}, "out": args.out}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

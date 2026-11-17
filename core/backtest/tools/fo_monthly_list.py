"""T-2756: the F&O stock list per date from NSE UDiFF F&O bhavcopy files the owner downloaded by hand.

A file names every contract of its trade date; a stock with a stock future (STF) or stock option (STO) row was
derivatives-eligible that day. Only the symbols are kept, one sorted list per file date, in a small committed file
(``core/backtest/data/fo_list_monthly.json``), because nothing here may copy into the replay volume. The files are data:
each symbol is checked against the NSE symbol shape and nothing in them is run. Read-only on the inbox.

The list is a monthly SAMPLE of a list that changes on circular dates (see ``RULE_SOURCES``), so a join or an exit can
be up to about a month off; the backtest labels those trades FO_LIST_MONTHLY (``engine.fo_member``).

T-3448: the same files also build the point-in-time membership HISTORY (``backtest.core.fo_history``: member vs tradable,
uncertain spans bracketed, NSE circulars in ``CIRCULARS`` confirming dates), kept in the same file under "history"; daily
files (UDiFF ``BhavCopy_NSE_FO_*`` and the legacy ``fo<DD><MON><YYYY>bhav.csv.zip`` before 8 Jul 2024) give exact dates. A
list is kept only for a file day whose stocks differ from the day before (the same in_force answer, a small file).

    python -m backtest.tools.fo_monthly_list --dir <folder of F&O bhavcopy files> [--out <file>]
    python -m backtest.tools.fo_monthly_list --report [--out <file>]     # stocks per year, names that left
    python -m backtest.tools.fo_monthly_list --dir <folder> --lots [<file>]   # T-3127: dated contract lots (fo_lots.json)
"""
from __future__ import annotations

import argparse
import json
import re
from datetime import date, timedelta
from pathlib import Path

from backtest.core import FO_LIST_MONTHLY, fo_history
from backtest.tools.fo_bhavcopy import read_rows

SYMBOL = re.compile(r"[A-Z0-9&-]{1,30}")
DEFAULT_OUT = Path(__file__).resolve().parents[1] / "data" / "fo_list_monthly.json"
RETRIEVED = "2026-11-06"
RENAMES_RETRIEVED = "2026-11-15"   # T-3562
SOURCE = {"title": "NSE F&O bhavcopy archive: legacy fo<DD><MON><YYYY>bhav.csv.zip (1 Jun 2016 - 5 Jul 2024; 2016-06 to 2017-12 fetched 15 Nov 2026, T-3562) and UDiFF "
                   "BhavCopy_NSE_FO_0_0_0_<YYYYMMDD>_F_0000.csv.zip (from 8 Jul 2024), as named by NSE; fetched into "
                   "local-data/bhavcopy-inbox/fo by backtest.tools.fo_bhavcopy (its fetch log: NSE had no file for 30 Mar 2021)",
          "url": "https://nsearchives.nseindia.com/content/fo/BhavCopy_NSE_FO_0_0_0_YYYYMMDD_F_0000.csv.zip",
          "legacy_url": "https://nsearchives.nseindia.com/content/historical/DERIVATIVES/YYYY/MON/foDDMONYYYYbhav.csv.zip",
          "retrieved": "2026-11-13"}
METHOD = ("Symbols with an STF or STO row on the file's trade date, as NSE printed them. The list of date D is in force "
          "from D's open, until the next list: NSE issues the contract file before trading (NSE/FAOP/76899), so that "
          "day's stocks were known at its open; no price or volume of the file is kept or read.")
LABEL = ("A list per NSE F&O bhavcopy file day whose stocks changed (daily files from 1 Jun 2016, T-3524 / T-3562), so a join or "
         "exit is dated to the file day; a day without a file uses the latest earlier list, and a month with no file is "
         "UNKNOWN in history.months. Every F&O stock is replayed on the lot NSE printed for each contract on or before "
         "the session (fo_lots.json, from 8 Jul 2024); before that on the lot derived from the legacy file (labelled "
         "NSE_FO_BHAVCOPY_LOT_DERIVED, T-3806). Where no lot is known a current member uses today's lot (labelled "
         "CURRENT_CATALOGUE) and a stock no longer in today's NFO catalogue is NOT_EVALUATED (LOT_NOT_KNOWN).")
# T-3524: the month table starts at the research development start (the first NIFTY 5-minute session, June
# 2016), so the months the files do not reach show as UNKNOWN instead of being left out
MONTHS_FROM = "2016-06"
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
    # T-3562 (owner go-ahead 15 Nov 2026): the 14 rename candidates of the history (a symbol gone, a new one the next file
    # day), each read in NSE's own circular (an NSE F&O circular, else NSE Clearing's or NSE Listing's), retrieved
    # RENAMES_RETRIEVED; "from" is the circular's effective date and "new" today's name
    {"old": "IDFCBANK", "new": "IDFCFIRSTB", "from": "2019-01-16",
     "source": {"url": "https://archives.nseindia.com/content/circulars/FAOP39951.pdf",
                "title": "NSE/FAOP/39951 (15 Jan 2019, 09/2019): Change in Underlying Name & Symbol, IDFCBANK to IDFCFIRSTB w.e.f. 16 Jan 2019",
                "retrieved": RENAMES_RETRIEVED}},
    {"old": "KPIT", "new": "BSOFT", "from": "2019-02-26",
     "source": {"url": "https://archives.nseindia.com/content/circulars/FAOP40284.pdf",
                "title": "NSE/FAOP/40284 (21 Feb 2019, 27/2019): Change in Underlying Name & Symbol, KPIT to BSOFT (Birlasoft Limited) w.e.f. 26 Feb 2019",
                "retrieved": RENAMES_RETRIEVED}},
    {"old": "TATAGLOBAL", "new": "TATACONSUM", "from": "2020-02-27",
     "source": {"url": "https://archives.nseindia.com/content/circulars/FAOP43627.pdf",
                "title": "NSE/FAOP/43627 (24 Feb 2020, 13/2020): Change in Underlying Name & Symbol, TATAGLOBAL to TATACONSUM w.e.f. 27 Feb 2020",
                "retrieved": RENAMES_RETRIEVED}},
    {"old": "NIITTECH", "new": "COFORGE", "from": "2020-08-20",
     "source": {"url": "https://archives.nseindia.com/content/circulars/FAOP45387.pdf",
                "title": "NSE/FAOP/45387 (19 Aug 2020, 77/2020): Change in Underlying Name & Symbol, NIITTECH to COFORGE w.e.f. 20 Aug 2020",
                "retrieved": RENAMES_RETRIEVED}},
    {"old": "INFRATEL", "new": "INDUSTOWER", "from": "2020-12-18",
     "source": {"url": "https://archives.nseindia.com/content/circulars/FAOP46649.pdf",
                "title": "NSE/FAOP/46649 (15 Dec 2020, 110/2020): Change in Underlying Name & Symbol, INFRATEL to INDUSTOWER w.e.f. 18 Dec 2020",
                "retrieved": RENAMES_RETRIEVED}},
    {"old": "CADILAHC", "new": "ZYDUSLIFE", "from": "2022-03-07",
     "source": {"url": "https://archives.nseindia.com/content/circulars/FAOP51488.pdf",
                "title": "NSE/FAOP/51488 (3 Mar 2022, 20/2022): Change in Underlying Name & Symbol, CADILAHC to ZYDUSLIFE w.e.f. 7 Mar 2022",
                "retrieved": RENAMES_RETRIEVED}},
    {"old": "MOTHERSUMI", "new": "MOTHERSON", "from": "2022-06-09",
     "source": {"url": "https://archives.nseindia.com/content/circulars/CMPT52563.pdf",
                "title": "NCL/CMPT/52563 (8 Jun 2022), citing NSE/CML/52507 (3 Jun 2022): MOTHERSUMI to MOTHERSON, all contracts under the new symbol w.e.f. 9 Jun 2022",
                "retrieved": RENAMES_RETRIEVED}},
    {"old": "LTI", "new": "LTM", "from": "2022-12-05",
     "source": {"url": "https://archives.nseindia.com/content/circulars/CMPT54678.pdf",
                "title": "NCL/CMPT/54678 (2 Dec 2022), citing NSE F&O circular 150/2022 (download 54620): LTI futures and options carried forward as LTIM w.e.f. 5 Dec 2022 (LTIM became LTM on 27 Feb 2026, the LTIM row)",
                "retrieved": RENAMES_RETRIEVED}},
    {"old": "SRTRANSFIN", "new": "SHRIRAMFIN", "from": "2022-12-20",
     "source": {"url": "https://archives.nseindia.com/content/circulars/FAOP54822.pdf",
                "title": "NSE/FAOP/54822 (15 Dec 2022, 157/2022): Change in Underlying Name & Symbol, SRTRANSFIN to SHRIRAMFIN w.e.f. 20 Dec 2022",
                "retrieved": RENAMES_RETRIEVED}},
    {"old": "PVR", "new": "PVRINOX", "from": "2023-05-12",
     "source": {"url": "https://archives.nseindia.com/content/circulars/FAOP56644.pdf",
                "title": "NSE/FAOP/56644 (9 May 2023, 75/2023): Change in Underlying Name & Symbol, PVR to PVRINOX w.e.f. 12 May 2023",
                "retrieved": RENAMES_RETRIEVED}},
    {"old": "L&TFH", "new": "LTF", "from": "2024-04-23",
     "source": {"url": "https://archives.nseindia.com/content/circulars/CMPT61678.pdf",
                "title": "NCL/CMPT/61678 (22 Apr 2024), citing NSE/CML/61613 (16 Apr 2024): L&TFH to LTF, all contracts under the new symbol w.e.f. 23 Apr 2024",
                "retrieved": RENAMES_RETRIEVED}},
    {"old": "MCDOWELL-N", "new": "UNITDSPR", "from": "2024-06-07",
     "source": {"url": "https://archives.nseindia.com/content/circulars/CML62353.pdf",
                "title": "NSE/CML/62353 (6 Jun 2024, 0996/2024): Change in symbol of the Company, United Spirits Limited MCDOWELL-N to UNITDSPR w.e.f. 7 Jun 2024",
                "retrieved": RENAMES_RETRIEVED}},
    {"old": "GMRINFRA", "new": "GMRAIRPORT", "from": "2024-12-11",
     "source": {"url": "https://archives.nseindia.com/content/circulars/FAOP65454.pdf",
                "title": "NSE/FAOP/65454 (6 Dec 2024, 159/2024): Change in Underlying Name & Symbol, GMRINFRA to GMRAIRPORT w.e.f. 11 Dec 2024",
                "retrieved": RENAMES_RETRIEVED}},
    {"old": "ZOMATO", "new": "ETERNAL", "from": "2025-04-09",
     "source": {"url": "https://archives.nseindia.com/content/circulars/CMPT67495.pdf",
                "title": "NCL/CMPT/67495 (8 Apr 2025), citing NSE/CML/67420 (3 Apr 2025): ZOMATO to ETERNAL, all contracts under the new symbol w.e.f. 9 Apr 2025",
                "retrieved": RENAMES_RETRIEVED}},
]


# T-3448: NSE circulars that date a change the files can only bracket (backtest.core.fo_history.apply_circulars)
CIRCULARS = [
    {"symbol": s, "action": "EXCLUDE", "announced": "2025-10-24", "url": RULE_SOURCES[1]["url"], "title": RULE_SOURCES[1]["title"],
     "retrieved": RETRIEVED} for s in ("CYIENT", "HFCL", "NCC", "TITAGARH")
]


def stock_list(rows: list[dict]) -> tuple[date, list[str]]:
    """(trade date, sorted stock symbols as NSE printed them) of one day's rows. More than one trade date, or a row that
    is not a plain NSE symbol, refuses the file."""
    day, contracts = fo_history.day_contracts(rows)
    return day, _symbols(contracts)


def _symbols(contracts: dict) -> list[str]:
    symbols = sorted({s for by in contracts.values() for s in by})
    bad = [s for s in symbols if not SYMBOL.fullmatch(s)]
    if bad:
        raise ValueError(f"not NSE symbols: {bad[:3]}")
    return symbols


def build(files: list[Path], months_from: str = MONTHS_FROM) -> dict:
    renamed = {r["old"]: r["new"] for r in RENAMES}
    lists: dict[str, list[str]] = {}
    days: dict[date, dict] = {}
    pool: dict[frozenset, frozenset] = {}   # one object per expiry set: ~2,200 days x ~400 stocks stay small
    for path in sorted(files, key=_file_day):
        day, contracts = fo_history.day_contracts(read_rows(path))   # one file's rows at a time, dropped after
        if day in days:
            raise ValueError(f"two files for {day}")
        symbols = _symbols(contracts)
        if not symbols:
            raise ValueError(f"{path.name}: no stock futures or options rows")
        if not lists or list(lists.values())[-1] != symbols:
            lists[day.isoformat()] = symbols
        days[day] = {inst: {renamed.get(s, s): pool.setdefault(e, e) for s, e in by.items()} for inst, by in contracts.items()}
    sessions = _sessions(min(days), max(days)) if days else None
    history = fo_history.derive(days.items(), sessions)
    history["months"] = fo_history.month_coverage(sorted(days), months_from, sessions)
    conflicts = fo_history.apply_circulars(history["rows"], CIRCULARS)
    return {"schema": 1, "basis": FO_LIST_MONTHLY, "source": SOURCE, "retrieved": RETRIEVED, "method": METHOD, "label": LABEL,
            "rule_sources": RULE_SOURCES, "renames": RENAMES, "lists": dict(sorted(lists.items())),
            "history": {**fo_history.merge(history, None, None), "circular_conflicts": conflicts,
                        "rename_candidates": fo_history.rename_candidates(history["rows"])}}


def _file_day(path: Path) -> str:
    """Sort key: the trade date in an NSE file name (UDiFF YYYYMMDD, legacy fo<DD><MON><YYYY>bhav), else the name."""
    m = re.search(r"_(\d{8})_", path.name)
    if m:
        return m.group(1)
    m = re.match(r"fo(\d{2})([A-Za-z]{3})(\d{4})bhav", path.name)
    if m:
        from datetime import datetime
        return datetime.strptime("".join(m.groups()).title(), "%d%b%Y").strftime("%Y%m%d")
    return path.name


def _sessions(first: date, last: date) -> set | None:
    """The exchange's trading days (shared.session), so a gap between two files is told from a holiday; None when the
    calendar cannot be read (every weekday then counts: uncertain, never wrongly exact)."""
    try:
        from backtest.core.data import Sessions
        return set(Sessions().between(first, last))
    except Exception:  # noqa: BLE001 - no calendar: the weekday rule is the stricter one
        return None


def write(payload: dict, path: Path) -> None:
    """One list per line and one history row per line: a change shows as a few lines in a diff."""
    compact = {"separators": (",", ":"), "ensure_ascii": True}
    head = {k: v for k, v in payload.items() if k not in ("lists", "history")}
    lines = json.dumps(head, indent=1, ensure_ascii=True)[:-2].rstrip()
    body = ",\n".join(f"  {json.dumps(day)}: {json.dumps(symbols, **compact)}" for day, symbols in payload["lists"].items())
    text = f'{lines},\n "lists": {{\n{body}\n }}'
    history = payload.get("history")
    if history:
        meta = ",\n".join(f"  {json.dumps(k)}: {json.dumps(v, **compact)}" for k, v in history.items() if k not in ("rows", "months"))
        months = ",\n".join(f"   {json.dumps(k)}: {json.dumps(v, **compact)}" for k, v in (history.get("months") or {}).items())
        rows = ",\n".join(f"   {json.dumps(r, **compact)}" for r in history["rows"])
        text += f',\n "history": {{\n{meta},\n  "months": {{\n{months}\n  }},\n  "rows": [\n{rows}\n  ]\n }}'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text + "\n}\n", encoding="utf-8", newline="\n")


# T-3127: the dated lot of every stock contract, from the files that print it (UDiFF NewBrdLotQty, from 8 Jul 2024). The
# legacy fo<DD><MON><YYYY>bhav.csv files have no lot column (INSTRUMENT .. TIMESTAMP, checked on fo31OCT2023bhav.csv.zip
# 14 Nov 2026), so a contract before the first UDiFF file has no lot here: an exited stock's session stays
# NOT_EVALUATED, a current member's uses today's lot labelled (T-3607). No machine-readable dated source exists before
# it (T-3607, read 14 Nov 2026): NSE publishes each lot change as a separate PDF circular, a half-yearly review plus
# chained corporate-action updates (e.g. https://archives.nseindia.com/content/circulars/FAOP52040.pdf, NSE/FAOP/52040
# "Revision in Market Lot of Derivative Contracts on Individual Stock - Update", modifying NSE/FAOP/51841 of 31 Mar 2022
# and citing NSE/FAOP/51884), and a new stock's first lot sits in its inclusion circular, so a list rebuilt from them
# could silently miss a revision; those lots stay UNKNOWN from the circulars.
# T-3806 (17 Nov 2026): the legacy files still pin each contract's lot arithmetically, so those lots are DERIVED from the
# same stored NSE files (``derive_lots``, ``LotAcceptor``), labelled apart (LOT_DERIVED), never mixed with a printed lot.
DEFAULT_LOTS_OUT = Path(__file__).resolve().parents[1] / "data" / "fo_lots.json"
LOT_BASIS = "NSE_FO_BHAVCOPY_LOT"
LOT_DERIVED = "DERIVED"   # the 4th element of a derived row; read as basis NSE_FO_BHAVCOPY_LOT_DERIVED (backtest.core.data)
LOTS_METHOD = ("Per stock contract (STF / STO rows; symbol under today's name, RENAMES), the NewBrdLotQty NSE printed for "
               "it on each UDiFF file day; a row is kept when a contract first appears or its lot changes ([expiry, "
               "first file day, lot]). The lot of file day D is in force from D's open (NSE issues the contract file before "
               "trading). A lot is never carried to a day before its first file day. Legacy file days carry DERIVED rows "
               "([expiry, file day, lot, \"DERIVED\"], see \"derived\").")
DERIVED_METHOD = ("Legacy fo<DD><MON><YYYY>bhav.csv files print no lot, but every open interest (OPEN_INT, in shares) of a "
                  "contract is a whole number of lots, and its future's traded value (VAL_INLAKH, TRUNCATED to Rs 1,000: "
                  "2 contracts at 1115.55 of lot 500 = 11.1555 lakh print 11.15) is contracts x lot x prices that are "
                  "usually inside that day's LOW..HIGH. Per stock contract (symbol under today's name, expiry) and file day: "
                  "g = the gcd of the open interest of its future and options; a PIN is the ONE divisor of g inside "
                  "[value / (contracts x HIGH), (value + Rs 1,000) / (contracts x LOW)). A pin is ACCEPTED only when a "
                  "second source agrees: the same stock's other expiries pinned the same lot that day, or the contract's "
                  "own previous pin did, read from different figures (the same traded value twice proves nothing); a pin nobody "
                  "confirms waits, and one against the accepted lot turns that lot UNKNOWN until a lot is confirmed again (a "
                  "corporate action can leave the old lot dividing the open interest); so does a contract without a pin on a "
                  "day another expiry's accepted lot moves away from its own (a corporate action moves every expiry the same "
                  "day, PIIND 1 Nov 2024; a standing difference between expiries is a periodic revision and changes nothing). "
                  "No traded "
                  "future, several divisors, or no divisor "
                  "(a traded value outside the day's range happens): no pin, and the accepted lot stays while the open "
                  "interest still divides by it; when it does not, the lot turns UNKNOWN (a row with lot 0) until a new "
                  "lot is accepted. The lot of file day D is in force from D's open, like a printed lot. Proved on the UDiFF "
                  "files with their traded value truncated the legacy way (check_derived --truncate) and checked against "
                  "the lots NSE printed on the first UDiFF file (8 Jul 2024) for the contracts live across the switch "
                  "(\"check\"). Limits of that proof: it scores only accepted lots, so it says nothing about false UNKNOWNs; and "
                  "it cannot reproduce the legacy fault of a traded value outside the day's high/low, which the confirmation "
                  "rule covers and which was checked on the four known cases only (ADANIENT, CUMMINSIND, APOLLOTYRE, ARVIND).")
LEGACY_VALUE_STEP = 1000.0   # rupees: VAL_INLAKH printed in lakh to 2 decimals, truncated (17 Nov 2026 review, fo04OCT2016)

# (layout: date, instrument, stock future, stock option, symbol, expiry, open interest, contracts, traded value, value
# unit in rupees, value step in rupees (the band's width: the printed value is truncated to it), high, low). UDiFF
# TtlTrfVal is in rupees to the paisa (read on BhavCopy_NSE_FO_0_0_0_20240708_F_0000.csv, 17 Nov 2026)
_LOT_LAYOUTS = {
    "LEGACY": ("TIMESTAMP", "INSTRUMENT", "FUTSTK", "OPTSTK", "SYMBOL", "EXPIRY_DT", "OPEN_INT", "CONTRACTS", "VAL_INLAKH",
               1e5, LEGACY_VALUE_STEP, "HIGH", "LOW"),
    "UDIFF": ("TradDt", "FinInstrmTp", "STF", "STO", "TckrSymb", "XpryDt", "OpnIntrst", "TtlTradgVol", "TtlTrfVal",
              1.0, 0.01, "HghPric", "LwPric"),
}


def derive_lots(rows: list[dict], renamed: dict[str, str], truncate_to: float | None = None
                ) -> tuple[str | None, dict[tuple[str, str], tuple[int | None, int, tuple | None]]]:
    """T-3806 (DERIVED_METHOD): (file day ISO, {(symbol under today's name, expiry ISO): (pin, open-interest gcd,
    observation: the future's (traded value, contracts, high, low) or None)}) of one
    F&O bhavcopy, legacy or UDiFF (UDiFF only to prove the method against the lot it prints; ``truncate_to`` cuts its
    traded value to that many rupees first, the legacy file's way). pin: the one whole lot the day's figures allow, None
    when they pin none (no traded future, several divisors, or none). Contracts with no open interest are left out; a
    file without those columns pins nothing."""
    import math

    from backtest.tools.fo_bhavcopy import number, trade_day
    gcd: dict[tuple[str, str], int] = {}
    band: dict[tuple[str, str], tuple[float, float]] = {}
    seen: dict[tuple[str, str], tuple] = {}
    day = None
    spec = None
    for raw in rows:
        row = {str(k).strip(): str(v or "").strip() for k, v in raw.items() if k is not None}
        if spec is None:
            spec = next((s for s in _LOT_LAYOUTS.values() if s[1] in row), None)
            if spec is None:
                return None, {}
        when, kind, fut, opt, sym_col, exp_col, oi_col, n_col, val_col, unit, step, hi_col, lo_col = spec
        inst, sym = row.get(kind, ""), row.get(sym_col, "")
        if row.get(when):
            day = day or trade_day(row[when]).isoformat()
        if inst not in (fut, opt) or not sym or not row.get(exp_col):
            continue
        if not SYMBOL.fullmatch(sym):
            raise ValueError(f"not an NSE symbol {sym!r}")
        key = (renamed.get(sym, sym), trade_day(row[exp_col]).isoformat())
        oi = number(row.get(oi_col))
        if oi:
            gcd[key] = math.gcd(gcd.get(key, 0), int(round(oi)))
        if inst == fut:
            contracts, value = number(row.get(n_col)), number(row.get(val_col))
            high, low = number(row.get(hi_col)), number(row.get(lo_col))
            if contracts and value and high and low and 0 < low <= high:
                rupees = value * unit
                if truncate_to:
                    rupees, step = math.floor(rupees / truncate_to) * truncate_to, truncate_to
                band[key] = (rupees / (contracts * high), (rupees + step) / (contracts * low))
                seen[key] = (rupees, contracts, high, low)
    out: dict[tuple[str, str], tuple[int | None, int, tuple | None]] = {}
    for key, g in gcd.items():
        lo, hi = band.get(key, (None, None))
        if lo is None:
            out[key] = (None, g, None)
            continue
        fits = [d for d in range(max(1, math.ceil(lo)), min(g, math.ceil(hi) - 1) + 1) if g % d == 0 and d < hi]
        out[key] = (fits[0] if len(fits) == 1 else None, g, seen[key])
    return day, out


class LotAcceptor:
    """T-3806 (reviews 17 Nov 2026): turns each day's pins into the accepted derived lot per contract (DERIVED_METHOD).
    ``day(found)`` returns {(symbol, expiry): lot} for the contracts whose accepted lot changed that day (0 = UNKNOWN).
    ``found`` values are (pin, open-interest gcd[, observation]): the observation (the future's traded value, contracts,
    high, low) is what the pin was read from; the contract's own previous pin confirms a pin only when it was read from
    a DIFFERENT observation (the same figures twice prove nothing)."""

    def __init__(self) -> None:
        self.held: dict[tuple[str, str], int] = {}
        self.pin: dict[tuple[str, str], tuple[int, tuple | None]] = {}
        self.counts = {"accepted_pins": 0, "awaiting_confirmation": 0, "no_pin": 0, "turned_unknown": 0}

    def _unknown(self, key: tuple[str, str], changed: dict) -> None:
        self.counts["turned_unknown"] += 1
        changed[key] = self.held[key] = 0

    def day(self, found: dict[tuple[str, str], tuple]) -> dict[tuple[str, str], int]:
        by_stock: dict[str, list[tuple[tuple[str, str], int]]] = {}
        for key, item in found.items():
            if item[0]:
                by_stock.setdefault(key[0], []).append((key, item[0]))
        changed: dict[tuple[str, str], int] = {}
        moved: dict[str, set[tuple[int, int]]] = {}   # stock -> (old, new) accepted lots that changed today
        for key, item in sorted(found.items()):
            pin, g, obs = item[0], item[1], (item[2] if len(item) > 2 else None)
            if not pin:
                continue
            held = self.held.get(key)
            others = {p for k, p in by_stock.get(key[0], ()) if k != key}
            before = self.pin.get(key)
            self.pin[key] = (pin, obs)
            if held == pin:
                self.counts["accepted_pins"] += 1
                continue
            own_again = before is not None and before[0] == pin and not (obs is not None and before[1] == obs)
            if pin in others or own_again:
                self.counts["accepted_pins"] += 1
                if held:
                    moved.setdefault(key[0], set()).add((held, pin))
                changed[key] = self.held[key] = pin
                continue
            self.counts["awaiting_confirmation"] += 1
            if held:   # a pin against the accepted lot (a corporate action can keep the old lot dividing the OI):
                self._unknown(key, changed)   # UNKNOWN until one lot is confirmed again, never the old one
        for key, item in sorted(found.items()):
            pin, g = item[0], item[1]
            if pin:
                continue
            self.counts["no_pin"] += 1
            held = self.held.get(key)
            if not held:
                continue
            # review 2: only a CHANGE today of a sibling's accepted lot away from this contract's lot (a corporate action
            # moves every expiry the same day, PIIND 1 Nov 2024) says this contract's lot moved too; a standing
            # difference between expiries is a periodic revision (the far month listed with the new lot) and says nothing
            if any(old == held and new != held for old, new in moved.get(key[0], ())) or g % held:
                self._unknown(key, changed)
        return changed


def check_derived(files: list[Path], truncate_to: float | None = None) -> dict:
    """T-3806 proof on UDiFF files, where NSE prints the lot: every raw pin and every accepted lot in force (LotAcceptor
    over the files in day order) compared with the printed NewBrdLotQty. ``truncate_to`` (LEGACY_VALUE_STEP) first cuts
    the traded value the legacy way, so the proof holds under legacy conditions."""
    renamed = {r["old"]: r["new"] for r in RENAMES}
    acceptor = LotAcceptor()
    out = {"files": 0, "truncate_to": truncate_to, "pins": 0, "pins_same": 0, "pins_differ": 0, "no_pin": 0,
           "accepted": 0, "accepted_same": 0, "differ": []}
    for path in sorted((p for p in files if p.name.startswith("BhavCopy_NSE_FO_")), key=_file_day):
        rows = read_rows(path)
        printed = {}
        for raw in rows:
            if str(raw.get("FinInstrmTp") or "").strip() in ("STF", "STO") and str(raw.get("NewBrdLotQty") or "").strip():
                sym = str(raw.get("TckrSymb") or "").strip()
                printed[(renamed.get(sym, sym), str(raw.get("XpryDt") or "").strip()[:10])] = int(float(raw["NewBrdLotQty"]))
        day, found = derive_lots(rows, renamed, truncate_to)
        acceptor.day(found)
        out["files"] += 1
        for key, (pin, *_rest) in sorted(found.items()):
            if not pin:
                out["no_pin"] += 1
            else:
                out["pins"] += 1
                out["pins_same" if printed.get(key) == pin else "pins_differ"] += 1
            held = acceptor.held.get(key)
            if held:
                out["accepted"] += 1
                if printed.get(key) == held:
                    out["accepted_same"] += 1
                else:
                    out["differ"].append([day, key[0], key[1], held, printed.get(key)])
    return out


def build_lots(files: list[Path]) -> dict:
    """{symbol: [[expiry, from, lot(, "DERIVED")], ...]}: the lot NSE printed on each UDiFF file in ``files`` and, before
    them, the lot derived from each legacy file (T-3806, ``derive_lots`` + ``LotAcceptor``). One contract with two lots
    in one UDiFF file refuses the file."""
    renamed = {r["old"]: r["new"] for r in RENAMES}
    last: dict[tuple[str, str], tuple[int, bool]] = {}
    out: dict[str, list[list]] = {}
    days: list[str] = []
    derived_days: list[str] = []
    acceptor = LotAcceptor()
    legacy = sorted((p for p in files if re.match(r"fo\d{2}[A-Za-z]{3}\d{4}bhav", p.name)), key=_file_day)
    for path in legacy:
        day, found = derive_lots(read_rows(path), renamed)
        if day is None or not found:
            continue
        derived_days.append(day)
        for key, lot in sorted(acceptor.day(found).items()):
            if last.get(key) != (lot, True):
                last[key] = (lot, True)
                out.setdefault(key[0], []).append([key[1], day, lot, LOT_DERIVED])
    derived_at = {key: held[0] for key, held in last.items() if held[1]}   # in force on the last legacy day
    first_udiff: dict[tuple[str, str], int] = {}
    for path in sorted((p for p in files if p.name.startswith("BhavCopy_NSE_FO_")), key=_file_day):
        seen: dict[tuple[str, str], int] = {}
        day = None
        for raw in read_rows(path):
            inst = fo_history.UDIFF.get(str(raw.get("FinInstrmTp") or "").strip())
            sym, exp = str(raw.get("TckrSymb") or "").strip(), str(raw.get("XpryDt") or "").strip()[:10]
            day = day or str(raw.get("TradDt") or "").strip()[:10]
            lot = str(raw.get("NewBrdLotQty") or "").strip()
            if not inst or not sym or not exp or not lot:
                continue
            if not SYMBOL.fullmatch(sym):
                raise ValueError(f"{path.name}: not an NSE symbol {sym!r}")
            key, size = (renamed.get(sym, sym), exp), int(float(lot))
            if seen.setdefault(key, size) != size:
                raise ValueError(f"{path.name}: {key} printed with two lots {seen[key]} and {size}")
        if day is None:
            continue
        if not days:   # the first printed file checks every derived lot still in force on it
            first_udiff = dict(seen)
        days.append(day)
        for key, size in sorted(seen.items()):
            if last.get(key) != (size, False):
                last[key] = (size, False)
                out.setdefault(key[0], []).append([key[1], day, size])
    payload = {"schema": 1, "basis": LOT_BASIS, "source": SOURCE, "method": LOTS_METHOD,
               "first": min(days) if days else None, "last": max(days) if days else None, "files": len(days)}
    if derived_days:
        check = {"contracts": 0, "same": 0, "differ": []}
        for key, size in sorted(first_udiff.items()):
            held = derived_at.get(key)
            if held:
                check["contracts"] += 1
                check["same"] += held == size
                if held != size:
                    check["differ"].append([key[0], key[1], held, size])
        payload["derived"] = {"basis": "NSE_FO_BHAVCOPY_LOT_DERIVED", "method": DERIVED_METHOD,
                              "first": min(derived_days), "last": max(derived_days), "files": len(derived_days),
                              "contract_days": acceptor.counts, "check": check}
    payload["lots"] = dict(sorted(out.items()))
    return payload


def write_lots(payload: dict, path: Path) -> None:
    """One stock per line: a lot revision shows as a few lines in a diff."""
    head = {k: v for k, v in payload.items() if k != "lots"}
    lines = json.dumps(head, indent=1, ensure_ascii=True)[:-2].rstrip()
    body = ",\n".join(f"  {json.dumps(s)}: {json.dumps(rows, separators=(',', ':'))}" for s, rows in payload["lots"].items())
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f'{lines},\n "lots": {{\n{body}\n }}\n}}\n', encoding="utf-8", newline="\n")


# T-3448: an exclusion leaves the far contract trading up to three monthly expiries; a continuous series' last bar is
# its last tradable day, so the last day NSE still issued new contracts is up to this many days before it (bracketed)
WINDUP_DAYS = 92


def add_continuous(payload: dict) -> None:
    """Fold the current F&O stocks' Kite continuous futures segments into the history, for the dates before the first
    bhavcopy file only (``History.covered``: a file day always answers from the files)."""
    from backtest.core import continuous, data_root, load_config
    from backtest.core.data import CONTINUOUS_KIND, Cache
    from shared.contracts.kite_names import INDEX_SPOT_NAMES
    config = load_config()
    cache = Cache(data_root(config), config)
    first_file = (payload["history"]["coverage"].get(fo_history.BHAVCOPY) or {}).get("first")
    rows, lo, hi = [], None, None
    store = cache.own / CONTINUOUS_KIND
    for folder in sorted(p for p in store.iterdir() if p.is_dir()) if store.is_dir() else []:
        name = folder.name
        if name in INDEX_SPOT_NAMES:
            continue
        got = cache.continuous_futures(name, adjusted=False)
        segments = [(s[0].session, s[-1].session) for s in got.get("segments") or [] if s]
        if not segments:
            continue
        cash = [b.session for b in cache.daily(name)]
        entry_seen = sum(1 for d in cash if d < segments[0][0]) >= continuous.HOLE_MIN_SESSIONS
        rows += fo_history.from_continuous(name, segments, entry_seen, WINDUP_DAYS)
        lo = min(lo or segments[0][0], segments[0][0])
        hi = max(hi or segments[-1][1], segments[-1][1])
    if not rows:
        return
    if first_file:
        hi = min(hi, date.fromisoformat(first_file) - timedelta(days=1))
    merged = fo_history.merge({"rows": payload["history"]["rows"], "coverage": payload["history"]["coverage"]}, rows, (lo, hi))
    payload["history"] = {**payload["history"], **merged}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dir", help="folder of NSE F&O bhavcopy files (UDiFF BhavCopy_NSE_FO_* and legacy fo*bhav.csv.zip)")
    parser.add_argument("--out", default=str(DEFAULT_OUT), help="output file (default: the committed list)")
    parser.add_argument("--report", action="store_true", help="print the history's report instead of building")
    parser.add_argument("--months-from", default=MONTHS_FROM, help="first month (YYYY-MM) of the month table (T-3524)")
    parser.add_argument("--bars-dir", help="with --report: a folder of stored bars (<data root>/backtest/day) to list members with none")
    parser.add_argument("--continuous", action="store_true",
                        help="also read the backtest's Kite continuous futures store (data root) for the dates before the first "
                             "file: SURVIVORS ONLY (today's F&O stocks), labelled so")
    parser.add_argument("--lots", nargs="?", const=str(DEFAULT_LOTS_OUT),
                        help="T-3127: build only the dated contract lots from --dir's files: printed (UDiFF) and derived (legacy, T-3806) "
                             "(default: the committed fo_lots.json)")
    parser.add_argument("--check-derived", action="store_true",
                        help="T-3806: run the derived-lot method on --dir's UDiFF files and compare with the printed lots")
    parser.add_argument("--truncate", action="store_true",
                        help="with --check-derived: first cut each traded value to Rs 1,000 the legacy way")
    args = parser.parse_args(argv)
    if args.check_derived:
        if not args.dir:
            parser.error("--dir is required with --check-derived")
        found = check_derived(sorted(Path(args.dir).glob("BhavCopy_NSE_FO_*")),
                              LEGACY_VALUE_STEP if args.truncate else None)
        print(json.dumps(found | {"differ": found["differ"][:50], "differ_count": len(found["differ"])}))
        return 0 if not found["differ"] else 1
    if args.lots:
        if not args.dir:
            parser.error("--dir is required with --lots")
        payload = build_lots(sorted(Path(args.dir).glob("*")))
        write_lots(payload, Path(args.lots))
        print(json.dumps({k: payload[k] for k in ("first", "last", "files")} | {"stocks": len(payload["lots"]), "out": args.lots}))
        return 0
    if args.report:
        payload = json.loads(Path(args.out).read_text(encoding="utf-8"))
        if not payload.get("history"):
            print(f"{args.out} has no membership history: build it from daily F&O bhavcopy files first")
            return 1
        have = None
        if args.bars_dir:
            from backtest.core import file_name
            held = {p.name.split(".")[0] for p in Path(args.bars_dir).iterdir()}
            have = {s for s in {r["symbol"] for r in payload["history"]["rows"]} if file_name(s) in held}
        print(json.dumps(fo_history.report(fo_history.History(payload["history"]), have), indent=1))
        return 0
    if not args.dir:
        parser.error("--dir is required to build")
    files = sorted(p for p in Path(args.dir).glob("*") if p.suffix in (".zip", ".csv")
                   and (p.name.startswith("BhavCopy_NSE_FO_") or re.match(r"fo\d{2}[A-Za-z]{3}\d{4}bhav", p.name)))
    if not files:
        print(f"no F&O bhavcopy files in {args.dir}")
        return 1
    payload = build(files, args.months_from)
    if args.continuous:
        add_continuous(payload)
    write(payload, Path(args.out))
    history = payload["history"]
    print(json.dumps({"files": len(files), "lists": len(payload["lists"]), "history_rows": len(history["rows"]),
                      "circular_conflicts": len(history["circular_conflicts"]),
                      "rename_candidates": len(history.get("rename_candidates") or []),
                      "months": fo_history.month_summary(history.get("months") or {}), "out": args.out}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

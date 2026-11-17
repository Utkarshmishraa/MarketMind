"""T-1582: the point-in-time stock universe from NSE capital-market (CM) daily bhavcopy files.

The live equity universe is the NIFTY Total Market list, and the backtest only has snapshots of it from 14 Oct 2026, so
every earlier stock-session was NOT_EVALUATED (NO_POINT_IN_TIME_UNIVERSE). The CM bhavcopy lists every security that
traded each day, delisted ones included, at the prices of that day (not adjusted later for splits). This tool applies
the house liquidity rule (config/ideas.yaml ``universe.min_price`` and ``universe.min_avg_turnover_cr``) as of each
session's open, using only earlier sessions:

- the stock traded in the previous session, in one of the configured series (backtest.yaml
  ``engine.equity.point_in_time_universe.series``);
- that previous close is at least ``min_price``;
- the mean traded value (Rs) of its own last ``TURNOVER_SESSIONS`` traded sessions is at least ``min_avg_turnover_cr``
  crore. With fewer sessions it is not a member yet (no partial average).

A renamed stock keeps its ISIN, so every member is named by the symbol its ISIN carried on the latest file day: history
before a rename joins the current-name replay bars. The result is written as runs of day indexes per symbol
(``catalogue/cm_liquidity_universe.json.gz`` under the data root) and read by ``backtest.core.data``. Members
without replay bars (delisted, never fetched) are counted NOT_EVALUATED by the backtest, never dropped silently.

Column names: UDiFF CM file (from 8 Jul 2024, ``BhavCopy_NSE_CM_0_0_0_<YYYYMMDD>_F_0000.csv.zip``) and the legacy
``cm<DD><MON><YYYY>bhav.csv.zip``. UNVERIFIED below: check one real file of each format before trusting a build.
T-3806: ``fetch`` downloads the missing files of a span from NSE's public archive into the CM inbox, with the F&O fetch's
own rules (backtest.tools.fo_bhavcopy.fetch: one request per session day at least ``--pause`` seconds apart, slower in
market hours, a browser User-Agent, files already there skipped and never replaced, a 404 recorded as "no file", a stop
at the first refusal or after a run of errors; resumable: run it again). Each file fetched gets one row in the inbox's
``retrieved.jsonl`` (file, URL, retrieved instant, bytes, sha256: D-004). The lead runs it only with the owner's yes
(about 1,950 files for 2017-11 to 2025-09; never run by a job). No Kite, no order.

    python -m backtest.tools.cm_bhavcopy [--dir <bhavcopy folder>] [--out <file>]
    python -m backtest.tools.cm_bhavcopy fetch --from 2017-11-01 --to 2025-09-30 [--dir <inbox>] [--pause 3]
"""
from __future__ import annotations

import argparse
import gzip
import json
import os
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Iterable

from backtest.core.stored_universe import TURNOVER_SESSIONS, liquidity_runs
from backtest.tools.fo_bhavcopy import bhavcopy_files, number as _num, read_rows, trade_day as _day

SOURCE = "NSE CM bhavcopy (every security traded that day, delisted ones included; prices as traded, unadjusted)"
# T-3806: where NSE keeps the daily CM files (URL patterns as the archive names them; NOT retrieved yet: the first fetched
# file of each layout is the check, and ``normalise`` refuses a header that is neither layout). The UDiFF CM file name is
# the one of the 6 Nov 2026 file in local-data/bhavcopy-inbox/cm; the switch day is the F&O one (fo_bhavcopy.UDIFF_FROM).
SOURCES = {
    "page": {"title": "NSE All Reports - Equities (daily CM bhavcopy)", "url": "https://www.nseindia.com/all-reports"},
    "UDIFF": {"title": "NSE UDiFF CM bhavcopy, BhavCopy_NSE_CM_0_0_0_<YYYYMMDD>_F_0000.csv.zip",
              "url": "https://nsearchives.nseindia.com/content/cm/BhavCopy_NSE_CM_0_0_0_{ymd}_F_0000.csv.zip"},
    "LEGACY": {"title": "NSE legacy CM bhavcopy, cm<DD><MON><YYYY>bhav.csv.zip",
               "url": "https://nsearchives.nseindia.com/content/historical/EQUITIES/{yyyy}/{mon}/cm{dd}{mon}{yyyy}bhav.csv.zip"},
}
MANIFEST = "retrieved.jsonl"


def file_url(day: date) -> tuple[str, str]:
    """(file name, NSE URL) of a session day's CM bhavcopy: legacy before the UDiFF switch, UDiFF from it."""
    from backtest.tools.fo_bhavcopy import UDIFF_FROM
    if day >= UDIFF_FROM:
        ymd = day.strftime("%Y%m%d")
        return f"BhavCopy_NSE_CM_0_0_0_{ymd}_F_0000.csv.zip", SOURCES["UDIFF"]["url"].format(ymd=ymd)
    mon = day.strftime("%b").upper()
    name = f"cm{day:%d}{mon}{day:%Y}bhav.csv.zip"
    return name, SOURCES["LEGACY"]["url"].format(yyyy=f"{day:%Y}", mon=mon, dd=f"{day:%d}")


def default_inbox() -> Path:
    """MM_CM_BHAVCOPY_INBOX, else the repository's local-data/bhavcopy-inbox/cm (beside the F&O inbox)."""
    from backtest.core import MIA_ROOT
    return Path(os.getenv("MM_CM_BHAVCOPY_INBOX", "").strip() or MIA_ROOT.parent / "local-data" / "bhavcopy-inbox" / "cm")


def fetch_main(argv: list[str]) -> int:
    """``fetch``: the missing CM files of [--from, --to] into the inbox (see the module text)."""
    from backtest.tools import fo_bhavcopy
    parser = argparse.ArgumentParser(prog="cm_bhavcopy fetch", description="download missing NSE CM bhavcopy files")
    parser.add_argument("--from", dest="first", required=True, help="first day, YYYY-MM-DD")
    parser.add_argument("--to", dest="last", required=True, help="last day, YYYY-MM-DD")
    parser.add_argument("--dir", default=None, help="inbox (default MM_CM_BHAVCOPY_INBOX or local-data/bhavcopy-inbox/cm)")
    parser.add_argument("--pause", type=float, default=fo_bhavcopy.PAUSE_SECONDS, help="seconds between two requests")
    args = parser.parse_args(argv)
    inbox = Path(args.dir) if args.dir else default_inbox()
    result = fo_bhavcopy.fetch(date.fromisoformat(args.first), date.fromisoformat(args.last), inbox, pause=args.pause,
                               name_url=file_url, manifest=inbox / MANIFEST)
    print(json.dumps({**result, "inbox": str(inbox)}))
    return 0 if result["status"] == "DONE" else 1
UNVERIFIED = ("CM bhavcopy column names (UDiFF TradDt/TckrSymb/SctySrs/ClsPric/TtlTrfVal/ISIN, legacy TIMESTAMP/SYMBOL/"
              "SERIES/CLOSE/TOTTRDVAL/ISIN) from NSE file layouts as recalled 24 Oct 2026; check one real file of each "
              "format before trusting a build")
FORMATS = {
    "udiff": {"date": "TradDt", "symbol": "TckrSymb", "series": "SctySrs", "close": "ClsPric", "value": "TtlTrfVal",
              "isin": "ISIN"},
    "legacy": {"date": "TIMESTAMP", "symbol": "SYMBOL", "series": "SERIES", "close": "CLOSE", "value": "TOTTRDVAL",
               "isin": "ISIN"},
}


def normalise(rows: list[dict]) -> list[dict]:
    """One day's file -> rows {date, symbol, series, close, value, isin}; the format is told by its header."""
    if not rows:
        return []
    keys = {str(k).strip() for k in rows[0] if k is not None}
    fmt = next((f for f in FORMATS.values() if {f["symbol"], f["close"], f["value"], f["date"]} <= keys), None)
    if fmt is None:
        raise ValueError(f"not a CM bhavcopy (header {sorted(keys)[:8]}...)")
    out = []
    for raw in rows:
        row = {str(k).strip(): (str(v).strip() if v is not None else "") for k, v in raw.items() if k is not None}
        close, value = _num(row.get(fmt["close"])), _num(row.get(fmt["value"]))
        if not row.get(fmt["symbol"]) or close is None or value is None:
            continue
        out.append({"date": _day(row[fmt["date"]]), "symbol": row[fmt["symbol"]],
                    "series": row.get(fmt["series"], ""), "close": close, "value": value,
                    "isin": row.get(fmt["isin"]) or None})
    return out


def build(days_rows: Iterable[list[dict]], min_price: float, min_avg_turnover_cr: float,
          series: Iterable[str] = ("EQ",), sessions: int = TURNOVER_SESSIONS) -> dict:
    """The house rule (backtest.core.stored_universe.liquidity_runs) on these files, with their source."""
    return {**liquidity_runs(days_rows, min_price, min_avg_turnover_cr, series, sessions), "source": SOURCE,
            "unverified": UNVERIFIED}


def write(result: dict, path: Path, files: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {**result, "files": files, "built_at": datetime.now(timezone.utc).isoformat()}
    tmp = path.with_name(path.name + ".tmp")
    with gzip.open(tmp, "wt", encoding="utf-8") as handle:
        json.dump(payload, handle, separators=(",", ":"))
    tmp.replace(path)


def settings(config: dict) -> dict:
    return ((config.get("engine") or {}).get("equity") or {}).get("point_in_time_universe") or {}


def main(argv: list[str] | None = None) -> int:
    import sys
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ["fetch"]:
        return fetch_main(argv[1:])
    from shared.contracts.ideas_params import load_params
    from backtest.core import data_root, load_config
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dir", default=None, help="bhavcopy folder (default <data root>/<bhavcopy_dir>)")
    parser.add_argument("--out", default=None, help="output file (default <data root>/<file>)")
    args = parser.parse_args(argv)
    config = load_config()
    cfg = settings(config)
    root = Path(os.getenv("MIA_BACKTEST_DATA_DIR", "").strip() or data_root(config) or ".")
    folder = Path(args.dir) if args.dir else root / str(cfg.get("bhavcopy_dir", "cm_bhavcopy"))
    out = Path(args.out) if args.out else root / str(cfg.get("file", "catalogue/cm_liquidity_universe.json.gz"))
    files = bhavcopy_files(folder)
    universe = load_params()["universe"]
    result = build((normalise(read_rows(p)) for p in files), float(universe["min_price"]),
                   float(universe["min_avg_turnover_cr"]), cfg.get("series") or ["EQ"])
    write(result, out, len(files))
    print(json.dumps({"files": len(files), "days": len(result["days"]), "symbols": len(result["runs"]),
                      "first": (result["days"] or [None])[0], "last": (result["days"] or [None])[-1], "out": str(out)}))
    return 0 if result["days"] else 1


if __name__ == "__main__":
    raise SystemExit(main())

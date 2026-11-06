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
No download here: the files are placed in the bhavcopy folder by hand (owner-approved fetch plan).

    python -m backtest.tools.cm_bhavcopy [--dir <bhavcopy folder>] [--out <file>]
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
from backtest.tools.fo_bhavcopy_iv import read_rows

SOURCE = "NSE CM bhavcopy (every security traded that day, delisted ones included; prices as traded, unadjusted)"
UNVERIFIED = ("CM bhavcopy column names (UDiFF TradDt/TckrSymb/SctySrs/ClsPric/TtlTrfVal/ISIN, legacy TIMESTAMP/SYMBOL/"
              "SERIES/CLOSE/TOTTRDVAL/ISIN) from NSE file layouts as recalled 24 Oct 2026; check one real file of each "
              "format before trusting a build")
FORMATS = {
    "udiff": {"date": "TradDt", "symbol": "TckrSymb", "series": "SctySrs", "close": "ClsPric", "value": "TtlTrfVal",
              "isin": "ISIN"},
    "legacy": {"date": "TIMESTAMP", "symbol": "SYMBOL", "series": "SERIES", "close": "CLOSE", "value": "TOTTRDVAL",
               "isin": "ISIN"},
}


def _day(text: str) -> date:
    text = str(text).strip()
    for fmt, part in (("%Y-%m-%d", text[:10]), ("%d-%b-%Y", text)):   # UDiFF 2024-07-08, legacy 01-JAN-2016
        try:
            return datetime.strptime(part, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"unreadable bhavcopy trade date {text!r}")


def _num(value) -> float | None:
    try:
        out = float(str(value).strip().replace(",", ""))
    except (TypeError, ValueError):
        return None
    return out if out == out else None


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


def bhavcopy_files(folder: Path) -> list[Path]:
    folder = Path(folder)
    return sorted(p for p in folder.glob("*") if p.is_file() and p.name.lower().endswith((".csv", ".csv.zip", ".zip")))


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
    from ideas.ideas.params import load_params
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

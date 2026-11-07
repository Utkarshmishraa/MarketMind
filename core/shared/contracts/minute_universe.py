"""The one minute-history universe: the F&O underlyings of the NFO option catalogue plus the NSE sector indices.

T-2262 (T-1960 follow-up): the jobs' minute_history fetch archives exactly these symbols and decisions' morning
readiness (ideas.batch_health) counts exactly these files, so both read this one list; decisions no longer
imports backtest for it. The catalogue file is written by the jobs' catalogue step (backtest.tools.catalogue).

T-2280: the ONE definition of an F&O underlying (``fno_underlyings_of``): the NSE symbol (index roots through
``kite_names.index_spot_name``) of every name with an unexpired NFO option (Kite segment NFO-OPT, CE/PE; Kite's dump
has no OPTIDX/OPTSTK column: an index option is one whose root is in ``kite_names.INDEX_SPOT_NAMES``). Two inputs feed
it, and the caller names its input, because they legitimately differ by up to a day:
  * the NFO option catalogue (``fno_underlyings``): what the minute-history fetch archived and readiness counts, and
    what replay reads by snapshot; it is rewritten by the jobs' catalogue step, so it can lag the live list;
  * the live Kite instrument master market-data caches (``master_fno_underlyings``): the collector's pinned core set
    at connect (T-1314), which must follow today's list and cannot depend on the replay data folder.
Same input, same set: both callers apply this one function (core/collector/tests/test_t2280_fno_underlyings.py).

T-3187: ``recorded_non_fno_stocks`` is the other list of the archive's folder, the stocks of the recorded daily universe
without derivatives (the replay's screen reads their 1-minute bars; live never recorded them before T-3050). Their files
carry the header kind ``NON_FNO_KIND``, never ``STOCK``: the collector pins every ``STOCK`` file of this folder on the
socket at connect (collector.load_universe), and these stocks trade to the CM_NONCAS close, not CM_CAS's.
"""
from __future__ import annotations

import csv
import json
from datetime import date
from pathlib import Path
from typing import Iterable, Mapping

from config_cache import memo_by_stat
from shared.contracts.kite_names import INDEX_SPOT_NAMES, index_spot_name
from shared.data_dirs import BACKTEST_DATA_DIR   # T-2508: the data keeps its folder (core/replay_lab/data)

CATALOGUE_FILE = BACKTEST_DATA_DIR / "catalogue" / "nfo_options.json"
DAY_DIR = BACKTEST_DATA_DIR / "universe" / "day"
NON_FNO_KIND = "STOCK_NONCAS"   # T-3187: data_quality.validate.SEGMENT_FOR_KIND reads it as the CM_NONCAS segment
SECTOR_INDICES = ("NIFTY 50", "NIFTY BANK", "NIFTY AUTO", "NIFTY FIN SERVICE", "NIFTY FMCG", "NIFTY IT",
                  "NIFTY MEDIA", "NIFTY METAL", "NIFTY PHARMA", "NIFTY PSU BANK", "NIFTY PVT BANK", "NIFTY REALTY",
                  "NIFTY ENERGY", "NIFTY INFRA", "NIFTY COMMODITIES", "NIFTY CONSUMPTION", "NIFTY HEALTHCARE",
                  "NIFTY OIL AND GAS", "NIFTY CONSR DURBL", "NIFTY CHEMICALS", "NIFTY CAPITAL MKT", "NIFTY IND DEFENCE")


_INDEX_SPOTS = frozenset(INDEX_SPOT_NAMES.values())


def fno_underlyings_of(rows: Iterable[Mapping], day: date | None = None, *, stocks_only: bool = True) -> frozenset[str]:
    """THE F&O-underlying definition over instrument rows of either input: a Kite instrument-master row (``segment``
    NFO-OPT, ``instrument_type`` CE/PE) or an option-catalogue row (all NFO-OPT, ``option_type`` CE/PE). ``day``: a
    contract expiring before it is ignored (None: the input lists only live contracts, as Kite publishes its dump).
    ``stocks_only`` (default) drops the index underlyings (NIFTY -> "NIFTY 50" ...)."""
    cutoff = day.isoformat() if day else ""
    names: set[str] = set()
    for row in rows:
        name = str(row.get("name") or "").strip()
        if not name or (row.get("segment") or "NFO-OPT") != "NFO-OPT":
            continue
        if (row.get("instrument_type") or row.get("option_type")) not in ("CE", "PE"):
            continue
        if cutoff and str(row.get("expiry") or "") < cutoff:
            continue
        names.add(index_spot_name(name))
    return frozenset(n for n in names if n not in _INDEX_SPOTS) if stocks_only else frozenset(names)


def fno_underlyings(catalogue: Path | None = None, day: date | None = None) -> frozenset[str]:
    """F&O stock underlyings of the NFO option catalogue (re-read when the file changes). Raises OSError / ValueError /
    KeyError when the catalogue is missing or unreadable; the caller decides the fallback."""
    path = Path(catalogue or CATALOGUE_FILE)
    return memo_by_stat(("fno_underlyings", str(path), day), [path],
                        lambda: fno_underlyings_of(json.loads(path.read_text(encoding="utf-8"))["rows"], day))


def master_fno_underlyings(master_csv: Path, day: date) -> frozenset[str]:
    """F&O stock underlyings of one cached Kite NFO instrument master (``instruments-NFO-<day>.csv``) on ``day``."""
    with open(master_csv, newline="", encoding="utf-8") as fh:
        return fno_underlyings_of(csv.DictReader(fh), day)


def minute_history_symbols(catalogue: Path | None = None, day: date | None = None) -> dict[str, str]:
    """File stem -> kind (STOCK for an F&O underlying, INDEX for a sector index) of the minute_history archive."""
    stems = {name.replace(" ", "_"): "STOCK" for name in fno_underlyings(catalogue, day)}
    stems.update({name.replace(" ", "_"): "INDEX" for name in SECTOR_INDICES})
    return stems


def recorded_non_fno_stocks(day_dir: Path | None = None, catalogue: Path | None = None) -> dict:
    """T-3187: {"stocks": {symbol: instrument token stamped in its daily file}, "unreadable": [file stems]} of the
    recorded daily universe (``universe/day``) less the F&O underlyings and the indices. A stock stays whatever its
    turnover: the replay's floors are judged per day, and today's floors would drop names it read then (2 Nov run: DBL,
    VESUVIUS). Raises like ``fno_underlyings`` when the catalogue cannot be read: without it no one can tell which stocks
    have no derivatives."""
    fno = fno_underlyings(catalogue)
    stocks: dict[str, int] = {}
    unreadable: list[str] = []
    for path in sorted(Path(day_dir or DAY_DIR).glob("*.json")):
        try:
            body = json.loads(path.read_text(encoding="utf-8"))
            symbol, token = str(body["symbol"]), int(body["instrument_token"])
        except (OSError, ValueError, KeyError, TypeError):
            unreadable.append(path.stem)
            continue
        if symbol in fno or symbol in _INDEX_SPOTS or symbol == "INDIA VIX" or symbol.startswith("NIFTY "):
            continue
        stocks[symbol] = token
    return {"stocks": stocks, "unreadable": unreadable}

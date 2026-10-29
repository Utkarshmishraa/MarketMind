"""T-2280: one definition of an F&O underlying (market_contracts.minute_universe.fno_underlyings_of). The collector's
pinned core set (T-1314, live instrument master) and the minute-history universe (T-2262, option catalogue) are the
same set when they read the same contracts; neither keeps its own NFO-OPT / expiry rule."""
from __future__ import annotations

import ast
import json
from datetime import date
from pathlib import Path
from types import SimpleNamespace

from market_contracts import minute_universe
from signal_engine import collector as col

MIA = Path(__file__).resolve().parents[2]
DAY = date(2026, 10, 29)
_COLS = "instrument_token,exchange_token,tradingsymbol,name,last_price,expiry,strike,tick_size,lot_size,instrument_type,segment,exchange\n"
# (token, tradingsymbol, name, expiry, type, segment)
CONTRACTS = (
    (9001, "AARTI26NOV500CE", "AARTI", "2026-11-24", "CE", "NFO-OPT"),
    (9002, "RELIANCE26NOV1400PE", "RELIANCE", "2026-11-24", "PE", "NFO-OPT"),
    (9003, "TCS26O293000CE", "TCS", "2026-10-29", "CE", "NFO-OPT"),           # expires today: still F&O today
    (9004, "NIFTY26NOV25000CE", "NIFTY", "2026-11-24", "CE", "NFO-OPT"),      # an index underlying
    (9005, "OLDCO26SEP100CE", "OLDCO", "2026-09-29", "CE", "NFO-OPT"),        # expired
    (9006, "FUTONLY26NOVFUT", "FUTONLY", "2026-11-24", "FUT", "NFO-FUT"),     # a future, no option
)
NSE_EQ = {"AARTI": 1, "RELIANCE": 2, "TCS": 3, "OLDCO": 4, "FUTONLY": 5}


def _master(folder: Path) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "instruments-NSE-2026-10-29.csv").write_text(_COLS + "".join(
        f"{tok},0,{sym},,0,,0,0.05,1,EQ,NSE,NSE\n" for sym, tok in NSE_EQ.items()), encoding="utf-8")
    path = folder / "instruments-NFO-2026-10-29.csv"
    path.write_text(_COLS + "".join(f"{tok},0,{ts},{name},0,{exp},100,0.05,1,{typ},{seg},NFO\n"
                                    for tok, ts, name, exp, typ, seg in CONTRACTS), encoding="utf-8")
    return path


def _catalogue(path: Path) -> Path:
    """The jobs' catalogue step over the same contracts (replay_lab.tools.catalogue.download keeps NFO-OPT rows)."""
    rows = [{"tradingsymbol": ts, "instrument_token": tok, "name": name, "expiry": exp, "strike": 100.0,
             "option_type": typ, "lot_size": 1} for tok, ts, name, exp, typ, seg in CONTRACTS if seg == "NFO-OPT"]
    path.write_text(json.dumps({"fetched_at": "2026-10-29T03:00:00+00:00", "rows": rows}), encoding="utf-8")
    return path


def test_t2280_the_definition_stocks_unexpired_options_index_roots_mapped():
    rows = [{"name": n, "expiry": e, "instrument_type": t, "segment": s} for _k, _ts, n, e, t, s in CONTRACTS]
    assert minute_universe.fno_underlyings_of(rows, DAY) == {"AARTI", "RELIANCE", "TCS"}
    assert minute_universe.fno_underlyings_of(rows, DAY, stocks_only=False) == {"AARTI", "RELIANCE", "TCS", "NIFTY 50"}


def test_t2280_collector_core_and_minute_universe_get_the_same_set_from_the_same_contracts(tmp_path):
    master = _master(tmp_path / "cache")
    catalogue = _catalogue(tmp_path / "nfo_options.json")
    from_master = minute_universe.master_fno_underlyings(master, DAY)
    from_catalogue = minute_universe.fno_underlyings(catalogue, DAY)
    assert from_master == from_catalogue == {"AARTI", "RELIANCE", "TCS"}

    cfg = SimpleNamespace(universe=SimpleNamespace(core_indices=(), core_fno_underlyings=True))
    core = col.core_instruments(cfg, tmp_path / "cache", {}, DAY)
    assert set(core) == from_master                      # old collector code kept its own NFO-OPT / expiry loop
    stocks = {k for k, v in minute_universe.minute_history_symbols(catalogue, DAY).items() if v == "STOCK"}
    assert stocks == {"AARTI", "RELIANCE", "TCS"}        # "NIFTY" is no longer filed as a STOCK stem
    # day None: the catalogue is taken as Kite published it (live contracts only), so a stale row still counts
    assert "OLDCO" in minute_universe.fno_underlyings(catalogue)


def test_t2280_no_second_definition_in_the_callers():
    """The collector and the catalogue reader import the owner; neither re-reads NFO-OPT rows by hand."""
    for rel in ("signal_engine/collector.py", "replay_lab/tools/catalogue.py"):
        tree = ast.parse((MIA / rel).read_text(encoding="utf-8"))
        names = {a.name for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)
                 and n.module == "market_contracts.minute_universe" for a in n.names}
        assert names & {"master_fno_underlyings", "fno_underlyings", "fno_underlyings_of"}, rel
    text = (MIA / "signal_engine" / "collector.py").read_text(encoding="utf-8")
    assert '== "NFO-OPT"' not in text

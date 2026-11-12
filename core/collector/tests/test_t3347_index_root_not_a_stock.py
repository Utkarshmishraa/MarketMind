"""T-3347: NIFTYFPI "missing the whole day" on 11 Nov 2026 (CAPTURE_LOSS), and Kite history empty for it too.

Root cause: Kite's NFO dump lists NIFTYFPI (FUT + CE/PE, lot 1100) as an F&O name, but it is an index root: its spot is
the NSE index "NIFTY FPI 150" (segment INDICES, token 418825; cached masters 2-11 Nov 2026) and NSE lists no equity
NIFTYFPI. The collector never pinned it (core_instruments keeps NSE equities only), Kite has no stock minutes for it, yet
the after-close capture check expected it among the F&O stocks, so it was absent every session. Old behaviour: verdict
LOSS with NIFTYFPI absent. Now the capture check applies the collector's own rule (collector.without_nse_equity) and
lists it apart as not judged; an unreadable master drops nothing (a real stock missing still counts as lost)."""
from __future__ import annotations

from datetime import date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pyarrow  # noqa: F401

import shared.session
from collector import collector as col
from collector.store import ParquetStore
from collector.types import Bar
from data_quality import reconcile_day as rd

IST = shared.session.IST
DAY = date(2026, 11, 11)
_COLS = "instrument_token,exchange_token,tradingsymbol,name,last_price,expiry,strike,tick_size,lot_size,instrument_type,segment,exchange\n"


def _cache(folder: Path) -> Path:
    """The cached Kite masters as the 11 Nov dump has them: SBIN an equity, NIFTY FPI 150 an index, NIFTYFPI F&O only."""
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "instruments-NSE-2026-11-11.csv").write_text(
        _COLS + "779521,3045,SBIN,STATE BANK OF INDIA,0,,0,0.05,1,EQ,NSE,NSE\n"
        + '418825,1636,NIFTY FPI 150,"NIFTY FPI 150",0,,0,0,0,EQ,INDICES,NSE\n', encoding="utf-8")
    (folder / "instruments-NFO-2026-11-11.csv").write_text(
        _COLS + "1,0,SBIN26NOV800CE,SBIN,0,2026-11-24,800,0.05,750,CE,NFO-OPT,NFO\n"
        + '16610818,64886,NIFTYFPI26NOV1605CE,"NIFTYFPI",0,2026-11-23,1605,0.05,1100,CE,NFO-OPT,NFO\n', encoding="utf-8")
    return folder


def _bars(symbol: str) -> list[Bar]:
    start = datetime(DAY.year, DAY.month, DAY.day, 9, 15, tzinfo=IST)
    return [Bar(symbol, "1m", start + timedelta(minutes=i), 100.0, 101.0, 99.0, 100.0, 10, "TICKS") for i in range(360)]


def _check(tmp_path: Path, cache: Path | None) -> dict:
    store = ParquetStore(tmp_path / "store")
    for symbol in ("NIFTY_50", "SBIN"):
        store.replace_bars(symbol, DAY, _bars(symbol))
    kite = {"NIFTY_50": _bars("NIFTY_50"), "SBIN": _bars("SBIN")}   # Kite history holds nothing for NIFTYFPI
    return rd.capture_check(DAY, kite, tmp_path / "store", tmp_path, indices={"NIFTY_50"},
                            expected_stocks={"SBIN", "NIFTYFPI"}, insight_cache=cache)


def test_t3347_an_index_root_is_not_expected_as_a_stock(tmp_path):
    capture = _check(tmp_path, _cache(tmp_path / "cache"))
    assert capture["verdict"] == "COMPLETE", capture["plain"]
    assert capture["stocks"]["absent"] == [] and capture["stocks"]["expected"] == 1
    assert capture["stocks"]["not_equity"] == ["NIFTYFPI"] and "index root" in capture["stocks"]["not_equity_why"]


def test_t3347_an_unreadable_master_drops_nothing(tmp_path):
    capture = _check(tmp_path, tmp_path / "no-cache")
    assert capture["verdict"] == "LOSS" and capture["stocks"]["absent"] == ["NIFTYFPI"]


def test_t3347_the_collector_and_the_check_share_one_rule(tmp_path):
    cache = _cache(tmp_path / "cache")
    assert col.without_nse_equity({"SBIN", "NIFTYFPI"}, cache) == {"NIFTYFPI"}
    cfg = SimpleNamespace(universe=SimpleNamespace(core_indices=(), core_fno_underlyings=True))
    assert set(col.core_instruments(cfg, cache, {}, DAY)) == {"SBIN"}

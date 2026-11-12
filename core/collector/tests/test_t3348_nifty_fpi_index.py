"""T-3348: the NIFTY FPI 150 index (NSE INDICES token 418825) is captured as an index, like MIDCPNIFTY.

Its F&O root NIFTYFPI trades on NFO (FUT + CE/PE, lot 1100), but the one index-name home (shared.contracts.kite_names)
did not know it, so the collector's core set could not resolve the root to its spot and the minute universe counted
NIFTYFPI as an F&O stock (T-3347). Old behaviour: index_spot_name("NIFTYFPI") == "NIFTYFPI", core_instruments with
NIFTYFPI in core_indices pinned nothing for it (a core_instrument_missing WARN), and the live config did not list it.
Cached-master fixtures as in T-3347 (11 Nov 2026 dump rows), no Kite call."""
from __future__ import annotations

from datetime import date
from pathlib import Path
from types import SimpleNamespace

from collector import collector as col
from collector import config as C
from shared.contracts import kite_names as K
from shared.contracts.minute_universe import master_fno_underlyings

DAY = date(2026, 11, 11)
_COLS = "instrument_token,exchange_token,tradingsymbol,name,last_price,expiry,strike,tick_size,lot_size,instrument_type,segment,exchange\n"


def _cache(folder: Path) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "instruments-NSE-2026-11-11.csv").write_text(
        _COLS + "779521,3045,SBIN,STATE BANK OF INDIA,0,,0,0.05,1,EQ,NSE,NSE\n"
        + '288009,1125,NIFTY MID SELECT,"NIFTY MID SELECT",0,,0,0,0,EQ,INDICES,NSE\n'
        + '418825,1636,NIFTY FPI 150,"NIFTY FPI 150",0,,0,0,0,EQ,INDICES,NSE\n', encoding="utf-8")
    (folder / "instruments-NFO-2026-11-11.csv").write_text(
        _COLS + "1,0,SBIN26NOV800CE,SBIN,0,2026-11-24,800,0.05,750,CE,NFO-OPT,NFO\n"
        + '16610818,64886,NIFTYFPI26NOV1605CE,"NIFTYFPI",0,2026-11-23,1605,0.05,1100,CE,NFO-OPT,NFO\n', encoding="utf-8")
    return folder


def test_t3348_nifty_fpi_is_an_index_root_in_the_one_name_home():
    assert K.index_spot_name("NIFTYFPI") == "NIFTY FPI 150"
    assert K.index_root("NIFTY FPI 150") == K.index_root("NSE:NIFTY FPI 150") == "NIFTYFPI"
    assert K.option_exchange("NIFTYFPI") == "NFO" and K.index_daily_key("NIFTY FPI 150") == "NIFTYFPI"


def test_t3348_the_core_set_pins_the_nifty_fpi_150_spot_token(tmp_path):
    cfg = SimpleNamespace(universe=SimpleNamespace(core_indices=("MIDCPNIFTY", "NIFTYFPI"), core_fno_underlyings=True))
    core = col.core_instruments(cfg, _cache(tmp_path / "cache"), {}, DAY)
    assert core == {"NIFTY MID SELECT": 288009, "NIFTY FPI 150": 418825, "SBIN": 779521}


def test_t3348_nifty_fpi_is_not_an_f_and_o_stock_of_the_minute_universe(tmp_path):
    cache = _cache(tmp_path / "cache")
    assert master_fno_underlyings(cache / "instruments-NFO-2026-11-11.csv", DAY) == {"SBIN"}


def test_t3348_the_live_capture_config_pins_nifty_fpi_inside_the_instrument_ceiling():
    cfg = C.load_config()
    assert "NIFTYFPI" in cfg.universe.core_indices
    # one more pinned spot quote (quote-only: NIFTY FPI 150 is not a bar universe index, so no FUT volume token either)
    assert "NIFTY FPI 150" not in cfg.universe.indices
    assert len(cfg.universe.core_indices) + cfg.universe.max_symbols + len(cfg.universe.indices) + cfg.ws.watch_max \
        < cfg.ws.instrument_ceiling <= col.KITE_INSTRUMENTS_PER_CONNECTION

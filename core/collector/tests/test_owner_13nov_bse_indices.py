"""Owner 13 Nov 2026: "lets include sensex, finnifty and others indices to the list so their alerts also reaches here".
The collector's pinned core set now holds every index with listed options: NIFTYNXT50 from the NSE master and SENSEX /
BANKEX from the cached BSE master (their options trade on BFO). Old behaviour: core_instruments read the NSE master only,
so a BSE index in core_indices pinned nothing (a core_instrument_missing WARN), and the live config listed none of the
three. Cached-master fixtures from the 12 Nov 2026 dumps (instruments-NSE / -BSE, segment INDICES); no Kite call."""
from __future__ import annotations

from datetime import date
from pathlib import Path
from types import SimpleNamespace

from collector import collector as col
from collector import config as C

DAY = date(2026, 11, 13)
_COLS = "instrument_token,exchange_token,tradingsymbol,name,last_price,expiry,strike,tick_size,lot_size,instrument_type,segment,exchange\n"


def _cache(folder: Path, bse: bool = True) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "instruments-NSE-2026-11-12.csv").write_text(
        _COLS + '257801,1007,NIFTY FIN SERVICE,"NIFTY FIN SERVICE",0,,0,0,0,EQ,INDICES,NSE\n'
        + '270857,1058,NIFTY NEXT 50,"NIFTY NEXT 50",0,,0,0,0,EQ,INDICES,NSE\n', encoding="utf-8")
    if bse:   # an older BSE list still answers: an index token does not change
        (folder / "instruments-BSE-2026-11-08.csv").write_text(
            _COLS + '265,1,SENSEX,"SENSEX",0,,0,0,0,EQ,INDICES,BSE\n'
            + '274441,1072,BANKEX,"BSE INDEX BANKEX",0,,0,0,0,EQ,INDICES,BSE\n'
            + '286729,1120,SNSX50,"BSE INDEX SNSX50",0,,0,0,0,EQ,INDICES,BSE\n'   # T-3349 (T-3559's cached BSE row)
            + "500325,500325,RELIANCE,RELIANCE INDUSTRIES,0,,0,0.05,1,EQ,BSE,BSE\n", encoding="utf-8")
    return folder


def _cfg():
    return SimpleNamespace(universe=SimpleNamespace(core_indices=("FINNIFTY", "NIFTYNXT50", "SENSEX", "BANKEX", "SENSEX50"),
                                                    core_fno_underlyings=False))


def test_the_core_set_pins_the_bse_index_spots_from_the_cached_bse_master(tmp_path):
    core = col.core_instruments(_cfg(), _cache(tmp_path / "cache"), {}, DAY)
    assert core == {"NIFTY FIN SERVICE": 257801, "NIFTY NEXT 50": 270857, "SENSEX": 265, "BANKEX": 274441,
                    "SNSX50": 286729}


def test_without_a_cached_bse_master_the_bse_indices_are_missing_never_guessed(tmp_path):
    core = col.core_instruments(_cfg(), _cache(tmp_path / "cache", bse=False), {}, DAY)
    assert core == {"NIFTY FIN SERVICE": 257801, "NIFTY NEXT 50": 270857}


def test_the_live_capture_config_pins_every_index_with_options_inside_the_ceiling():
    cfg = C.load_config()
    assert {"NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY", "NIFTYNXT50", "SENSEX", "BANKEX", "SENSEX50"} <= set(cfg.universe.core_indices)
    assert len(cfg.universe.core_indices) + cfg.universe.max_symbols + len(cfg.universe.indices) + cfg.ws.watch_max \
        < cfg.ws.instrument_ceiling <= col.KITE_INSTRUMENTS_PER_CONNECTION

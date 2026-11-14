"""T-3596 (board review 12 Nov 2026): the engine read DEGRADED all session with "INSTRUMENT_DATA: BAJAJHLDNG=STALE".
BAJAJHLDNG left F&O after the October 2026 expiry (NSE F&O bhavcopy: no STF/STO row from 28 Oct 2026,
core/backtest/data/fo_list_monthly.json) but kept its minute_history STOCK file, and ``universe.stocks: fno_all`` took
every STOCK file: a thinly traded cash stock was warmed, scanned and health-counted as an F&O stock. Fails on the old
code: BAJAJHLDNG stayed in ``tokens``. SIMULATED instrument master rows, fixed day."""
import json
from datetime import date
from types import SimpleNamespace

from collector.collector import load_universe

COLS = "instrument_token,exchange_token,tradingsymbol,name,last_price,expiry,strike,tick_size,lot_size,instrument_type,segment,exchange\n"
DAY = date(2026, 11, 13)


def _world(tmp_path, nfo_rows):
    hist = tmp_path / "minute_history" / "minute"
    hist.mkdir(parents=True)
    for sym, kind, tok in (("NIFTY 50", "INDEX", 256265), ("RELIANCE", "STOCK", 738561), ("BAJAJHLDNG", "STOCK", 78081)):
        (hist / f"{sym.replace(' ', '_')}.json").write_text(json.dumps(
            {"symbol": sym, "kind": kind, "instrument_token": tok, "interval": "minute", "candles": []}))
    cache = tmp_path / "cache"
    cache.mkdir()
    (cache / "instruments-NFO-2026-11-13.csv").write_text(COLS + nfo_rows)
    cfg = SimpleNamespace(universe=SimpleNamespace(indices=("NIFTY 50",), stocks="fno_all", max_symbols=300))
    return load_universe(cfg, tmp_path, cache, history_dir=hist, today=DAY)


def test_a_stock_that_left_fno_is_not_a_universe_stock(tmp_path):
    u = _world(tmp_path, "9001,0,RELIANCE26NOV1400CE,RELIANCE,0,2026-11-24,1400,0.05,500,CE,NFO-OPT,NFO\n"
                         "9002,0,BAJAJHLDNG26OCT12000CE,BAJAJHLDNG,0,2026-10-27,12000,0.05,50,CE,NFO-OPT,NFO\n")
    assert u.tokens == {"NIFTY 50": 256265, "RELIANCE": 738561}        # old code: BAJAJHLDNG too
    assert "BAJAJHLDNG" not in u.kinds


def test_no_stock_options_in_the_master_drops_nothing_on_a_guess(tmp_path):
    u = _world(tmp_path, "1001,0,NIFTY26NOVFUT,NIFTY,0,2026-11-24,0,0.05,75,FUT,NFO-FUT,NFO\n")
    assert set(u.tokens) == {"NIFTY 50", "RELIANCE", "BAJAJHLDNG"}

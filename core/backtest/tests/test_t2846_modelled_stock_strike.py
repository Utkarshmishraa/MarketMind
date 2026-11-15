"""T-2846: a MODELLED stock option is named by its own strike, never read as a NIFTY-level one. The Backtest page
showed ``ICICILIFE26NOV23400PE~MODEL`` with ICICILIFE at Rs 429: the strike was 400 (the stock's own grid, 1 % of
spot -> step 5), the expiry 23 Nov 2026 (24 Nov is a holiday), and the old name ran the expiry day and the strike
together. The repository's config files, no Kite, no cache, no clock."""
from __future__ import annotations

from datetime import date

from backtest.core import engine, load_config

MODEL = engine.modelled_settings(load_config())
SESSION = date(2026, 11, 5)


def test_stock_at_429_gets_a_grid_near_430_on_its_own_step():
    step, basis = engine.strike_step("ICICILIFE", SESSION, 429.0, 429.0, MODEL)
    assert (step, basis) == (5.0, engine.FALLBACK_STRIKE)   # no NSE strike_steps row for a stock: 1 % of spot proxy
    contracts = engine.modelled_contracts("ICICILIFE", SESSION, 429.0, step, MODEL, engine.lot_reader("ICICILIFE", SESSION, MODEL, 750))
    strikes = sorted({c.strike for c in contracts})
    assert 430.0 in strikes and min(strikes) >= 350.0 and max(strikes) <= 510.0


def test_example_label_names_the_stock_strike_and_expiry_apart():
    contracts = engine.modelled_contracts("ICICILIFE", SESSION, 429.0, 5.0, MODEL, engine.lot_reader("ICICILIFE", SESSION, MODEL, 750))
    pe = next(c for c in contracts if c.expiry == date(2026, 11, 23) and c.strike == 400.0 and c.option_type == "PE")
    assert pe.tradingsymbol == "ICICILIFE 23NOV26 400 PE~MODEL"   # old: ICICILIFE26NOV23400PE~MODEL
    assert "23400" not in pe.tradingsymbol
    for c in contracts:   # every name carries its own strike as a separate word
        assert c.tradingsymbol.split()[2] == engine.format_strike(c.strike)


def test_modelled_name_keeps_weekly_expiries_of_one_month_apart():
    a = engine.modelled_name("NIFTY", date(2026, 10, 6), 25000.0, "CE")
    b = engine.modelled_name("NIFTY", date(2026, 10, 13), 25000.0, "CE")
    assert a == "NIFTY 06OCT26 25000 CE" and a != b
    assert engine.modelled_name("NAM-INDIA", date(2026, 11, 23), 900.0, "PE") == "NAM-INDIA 23NOV26 900 PE"

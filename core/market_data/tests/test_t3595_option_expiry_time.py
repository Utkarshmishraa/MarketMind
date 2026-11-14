"""T-3595: an option's expiry time comes from the session owner (shared.session), the index or the stock option instant
of the expiry's era; market_data/options.py no longer falls back to a hard-coded 15:30 and stock options no longer take
the index instant. Fixed dates in today's era (NSE-CAS-2026-09) and the 7 Dec 2026 era (NSE-CAS-2026-12)."""
from __future__ import annotations

from datetime import date, datetime, time

import pytest

import shared.session
from shared.contracts.option_contract import Contract
from market_data.options import IST, option_side, years_to_expiry

TODAY_ERA_EXPIRY = date(2026, 11, 24)    # a Tuesday in NSE-CAS-2026-09 (NIFTY weekly; stock monthly is the last Tuesday)
DEC_ERA_EXPIRY = date(2026, 12, 29)      # a Tuesday in NSE-CAS-2026-12 (the SEBI CAS review era, from 7 Dec 2026)
NOW = datetime(2026, 11, 16, 10, 0, tzinfo=IST)


def _schedule(stock_instant_dec: str | None):
    """The real schedule with the 7 Dec era's stock instant replaced (None: removed from every era)."""
    path = shared.session.DEFAULT_PATH
    text = path.read_text(encoding="utf-8")
    key = 'stock_option_expiry_instant: "15:30"'
    if stock_instant_dec is None:
        text = "\n".join(l for l in text.splitlines() if "stock_option_expiry_instant:" not in l)
    else:
        head, _, tail = text.rpartition(key)
        text = head + f'stock_option_expiry_instant: "{stock_instant_dec}"' + tail
    sched = shared.session.parse_schedule(text, path.parent / "market_calendar.json", str(path))
    assert not sched.errors or all("schedule invalid" not in e for e in sched.errors)
    return sched


def _contract(underlying: str, expiry: date) -> Contract:
    return Contract(tradingsymbol="X", instrument_token=1, underlying=underlying, expiry=expiry, strike=100.0,
                    option_type="CE", lot_size=1)


def test_schedule_states_stock_and_index_expiry_times_in_both_eras():
    s = shared.session.load()
    for expiry in (TODAY_ERA_EXPIRY, DEC_ERA_EXPIRY):
        assert s.option_expiry_instant(expiry, index=True) == time(15, 30)
        assert s.option_expiry_instant(expiry, index=False) == time(15, 30)
        assert shared.session.option_expiry_at(expiry, index=False) == datetime.combine(expiry, time(15, 30), IST)
    # trading stop on the expiry day: today's era both to the F&O end 15:40; from 7 Dec an expiring INDEX contract stops
    # 15:30 (SEBI para 4.2.4) while a STOCK contract trades to 15:45 (para 4.2.5)
    assert s.contract_close_time(TODAY_ERA_EXPIRY, TODAY_ERA_EXPIRY, index=True, any_day=True) == time(15, 40)
    assert s.contract_close_time(TODAY_ERA_EXPIRY, TODAY_ERA_EXPIRY, index=False, any_day=True) == time(15, 40)
    assert s.contract_close_time(DEC_ERA_EXPIRY, DEC_ERA_EXPIRY, index=True, any_day=True) == time(15, 30)
    assert s.contract_close_time(DEC_ERA_EXPIRY, DEC_ERA_EXPIRY, index=False, any_day=True) == time(15, 45)


def test_pre_cas_stock_instant_is_labelled_unvalidated():
    era = shared.session.load().era_of(date(2025, 6, 24))
    assert era.id == "NSE-PRE-CAS" and era.stock_option_expiry_instant == time(15, 30)
    assert any("stock_option_expiry_instant" in u for u in era.unvalidated)


def test_stock_option_reads_the_stock_instant_not_the_index_one(monkeypatch):
    sched = _schedule("15:45")              # a stock instant different from the index one, to tell them apart
    monkeypatch.setattr(shared.session, "load", lambda *a, **k: sched)
    stock = years_to_expiry(DEC_ERA_EXPIRY, NOW, index=False)
    index = years_to_expiry(DEC_ERA_EXPIRY, NOW, index=True)
    assert stock - index == pytest.approx(15 * 60 / (365 * 24 * 3600))
    assert _contract("RELIANCE", DEC_ERA_EXPIRY).expiry_at() == datetime(2026, 12, 29, 15, 45, tzinfo=IST)
    assert _contract("NIFTY", DEC_ERA_EXPIRY).expiry_at() == datetime(2026, 12, 29, 15, 30, tzinfo=IST)
    # today's era is untouched by the replaced row
    assert _contract("RELIANCE", TODAY_ERA_EXPIRY).expiry_at() == datetime(2026, 11, 24, 15, 30, tzinfo=IST)


def test_unknown_expiry_time_fails_closed(monkeypatch):
    # no era covers the day: no year fraction (was a 15:30 fallback), so no IV
    assert years_to_expiry(date(1999, 12, 30), datetime(1999, 12, 1, 10, 0, tzinfo=IST), index=True) is None
    # an era that does not state the stock instant: a stock option fails closed, the index one still prices
    sched = _schedule(None)
    monkeypatch.setattr(shared.session, "load", lambda *a, **k: sched)
    assert years_to_expiry(DEC_ERA_EXPIRY, NOW, index=False) is None
    assert years_to_expiry(DEC_ERA_EXPIRY, NOW, index=True) is not None
    with pytest.raises(shared.session.ScheduleError):
        _contract("RELIANCE", DEC_ERA_EXPIRY).expiry_at()
    leg = option_side({"last_price": 5.0}, strike=100.0, expiry=DEC_ERA_EXPIRY, spot=100.0, now=NOW, call=True,
                      index=False)
    assert leg["impliedVolatility"] is None and leg["lastPrice"] == 5.0

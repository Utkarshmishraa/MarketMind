"""T-1228: hourly closes of a session, the confirmed-break entry, the chase cap and the EMA confluence, on SIMULATED bars (no
replay cache, no Kite). The study reports; it never changes a live rule."""
from __future__ import annotations

from datetime import date, datetime, time, timedelta

from shared.contracts.option_contract import Contract
from shared.contracts.ideas_params import load_params
from shared.session import IST
from shared.contracts.bar import Bar
from option_charges import load_costs
from backtest.tools import confirmed_break_study as cb
from backtest.tools import target_exit_study as tes

DAY = date(2026, 10, 21)   # a normal session, 09:15-15:30 (config/session_schedule.yaml)
CONTRACT = Contract("AXISBANK26OCT1260CE", 1, "AXISBANK", date(2026, 10, 27), 1260.0, "CE", 625)


def at(hm: str) -> datetime:
    return datetime.combine(DAY, time.fromisoformat(hm), IST)


def minutes(start: str, n: int, price) -> list[Bar]:
    return [Bar(at(start) + timedelta(minutes=i), price(i), price(i), price(i), price(i), 0) for i in range(n)]


def cand(hours, premium_from: str = "10:31", n: int = 120, premium=lambda i: 20.0 + 0.05 * i) -> tes.Candidate:
    return tes.Candidate("REAL_OPTION", "AXISBANK", DAY, CONTRACT, 20.0, at("10:20"), at("10:31"), 17.0,
                         [24.0, 27.0, 30.0], 1262.0, 20.0, minutes(premium_from, n, premium), None, [],
                         1260.0, [(at(h), close) for h, close in hours])


def test_confirmed_entry_waits_for_the_first_hourly_close_beyond_the_level():
    already = cand([("10:15", 1261.0)])                         # an hour closed above 1260 before the activation
    assert cb.confirmed(already) is already
    later = cb.confirmed(cand([("10:15", 1259.0), ("11:15", 1258.0), ("12:15", 1263.0)]))
    assert later.activated_at == at("12:15") and later.entry == 20.0 + 0.05 * 103   # premium close of the 12:14 bar
    assert later.premium[0].ts == at("12:15")
    assert cb.confirmed(cand([("10:15", 1259.0), ("11:15", 1258.0)])) == "never confirmed by an hourly close"


def test_chase_cap_skips_a_confirmation_premium_too_far_above_the_entry():
    fns = cb.variant_functions({**load_params()["option_levels"], "exits": load_params()["exits"], "ambiguous_bar_rule": load_params()["ambiguous_bar_rule"]}, __import__('option_charges').costs_on_base(load_costs(), None))
    c = cand([("10:15", 1259.0), ("11:15", 1263.0)])            # confirmed at 11:15: premium 20 + 0.05 x 43 = 22.15
    assert isinstance(fns["H1 hourly-close confirmation"](c), dict)                       # +10.75 % above the entry
    assert fns["H3 H1 + skip if > 10 % above entry"](c) == "premium more than 10 % above the entry"
    assert isinstance(fns["H4 H1 + skip if > 20 % above entry"](c), dict)


def test_ema_confluence_reads_daily_closes_before_the_session_and_needs_200(monkeypatch):
    c = cand([("10:15", 1261.0)])                               # level 1260, ATR 20: within 10 of an EMA is near
    days = [(DAY - timedelta(days=300 - i), 1255.0) for i in range(300)] + [(DAY, 5000.0)]   # the session's own close ignored
    monkeypatch.setattr(cb, "_daily", lambda symbol: tuple(days))
    assert cb.near_ema(c) is True
    monkeypatch.setattr(cb, "_daily", lambda symbol: tuple((d, 1200.0) for d, _ in days))
    assert cb.near_ema(c) is False
    monkeypatch.setattr(cb, "_daily", lambda symbol: tuple(days[-150:]))
    assert cb.near_ema(c) == "fewer than 200 daily bars"

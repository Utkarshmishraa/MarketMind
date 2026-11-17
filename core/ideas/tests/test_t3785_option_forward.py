"""T-3785: one forward for option prices, IV and Greeks (shared.contracts.option_facts.option_forward).

Recorded-style chains of the pricing report (local-data/reviews/2026-11-17-pricing-model-report.md 3.2): the parity
forward sits off the spot carried at the rate by the median gaps measured on 11 sessions (NIFTY -10.6 points,
BANKNIFTY +44.8). Quotes are Black-76 prices on that forward, so the true IV is known. Fixed clock, no network.
"""
from __future__ import annotations

import math
from datetime import date, datetime

import pytest

from shared.contracts import option_facts as of
from ideas import ask_contract, option_guide

RATE = 0.0552                      # config/market_rates.yaml, the rate the report used
YEARS = 7 / 365
VOL = 0.15
CASES = {   # root: (spot, parity forward minus spot e^(rT) in points, strike step)
    "NIFTY": (25900.0, -10.6, 50.0),
    "BANKNIFTY": (58000.0, 44.8, 100.0),
}


def _chain(root: str):
    spot, gap, step = CASES[root]
    fwd = spot * math.exp(RATE * YEARS) + gap
    atm = round(spot / step) * step
    strikes = [atm + i * step for i in range(-5, 6)]
    pairs = [(k, of.black76_price(fwd, k, YEARS, VOL, RATE, "CE"), of.black76_price(fwd, k, YEARS, VOL, RATE, "PE"))
             for k in strikes]
    return spot, fwd, atm, pairs


def _parity_error(pairs, forward):
    """Median |(C - P) - e^(-rT) (F - K)| per strike pair, rupees (the report's 3.2 measure)."""
    errs = sorted(abs((c - p) - math.exp(-RATE * YEARS) * (forward - k)) for k, c, p in pairs)
    return errs[len(errs) // 2]


@pytest.mark.parametrize("root", sorted(CASES))
def test_parity_forward_recovers_the_forward_and_bounds_the_parity_error(root):
    spot, fwd, _, pairs = _chain(root)
    got = of.option_forward(spot=spot, years=YEARS, rate=RATE, pairs=pairs)
    assert got.basis == of.FORWARD_PARITY and not got.approximate
    assert got.forward == pytest.approx(fwd, abs=1e-6)
    assert _parity_error(pairs, got.forward) < 0.01                          # was Rs 0.9-3.5 on real quotes
    old = spot * math.exp(RATE * YEARS)                                        # the old basis: spot at the rate
    assert _parity_error(pairs, old) == pytest.approx(abs(CASES[root][1]) * math.exp(-RATE * YEARS), rel=1e-6)
    assert _parity_error(pairs, old) > 10                                      # the defect: Rs 10.6 / 44.6 per pair


@pytest.mark.parametrize("root", sorted(CASES))
def test_atm_iv_on_the_forward_is_the_quoted_iv_and_the_spot_basis_was_off(root):
    spot, _, atm, pairs = _chain(root)
    fwd = of.option_forward(spot=spot, years=YEARS, rate=RATE, pairs=pairs)
    k, call, put = next(p for p in pairs if p[0] == atm)
    new = of.implied_vol(call, fwd.underlying(spot), k, YEARS, RATE, "CE")
    old = of.implied_vol(call, spot, k, YEARS, RATE, "CE")
    assert new == pytest.approx(VOL, abs=1e-7)
    assert abs(old - VOL) * 100 > 0.15                                         # NIFTY 0.2, BANKNIFTY 0.5 vol points
    assert of.implied_vol(put, fwd.underlying(spot), k, YEARS, RATE, "PE") == pytest.approx(VOL, abs=1e-7)


def test_order_parity_then_future_then_spot_at_rate_labelled_approximate():
    spot, fwd, _, pairs = _chain("NIFTY")
    assert of.option_forward(spot=spot, years=YEARS, rate=RATE, pairs=pairs, future=1.0).basis == of.FORWARD_PARITY
    fut = of.option_forward(spot=spot, years=YEARS, rate=RATE, pairs=[(25900.0, None, 5.0)], future=fwd + 1)
    assert fut.basis == of.FORWARD_FUTURE and fut.forward == fwd + 1 and "future" in fut.label
    plain = of.option_forward(spot=spot, years=YEARS, rate=RATE)
    assert plain.basis == of.FORWARD_SPOT and plain.approximate and plain.label.startswith("approximate")
    assert plain.forward == pytest.approx(spot * math.exp(RATE * YEARS))
    assert of.option_forward(spot=0, years=YEARS, rate=RATE) is None


def test_spot_at_rate_gives_exactly_the_old_numbers():
    plain = of.option_forward(spot=25900.0, years=YEARS, rate=RATE)
    assert plain.carry_yield == 0.0 and plain.underlying(25800.0) == 25800.0
    assert plain.delta(25900.0, 26000.0, YEARS, VOL, "CE") == of.bs_delta(25900.0, 26000.0, YEARS, VOL, RATE, "CE")
    assert plain.theta_per_day(25900.0, 26000.0, YEARS, VOL, "PE") == of.bs_theta_per_day(25900.0, 26000.0, YEARS, VOL, RATE, "PE")


@pytest.mark.parametrize("side", ["CE", "PE"])
def test_forward_greeks_match_finite_differences_of_the_forward_price(side):
    spot, _, atm, pairs = _chain("BANKNIFTY")
    fwd = of.option_forward(spot=spot, years=YEARS, rate=RATE, pairs=pairs)

    def price(level, years=YEARS):
        return of.bs_price(fwd.underlying(level, years), atm, years, VOL, RATE, side)
    h = 1.0
    assert fwd.delta(spot, atm, YEARS, VOL, side) == pytest.approx((price(spot + h) - price(spot - h)) / (2 * h), rel=1e-5)
    assert fwd.gamma(spot, atm, YEARS, VOL) == pytest.approx(
        (price(spot + h) - 2 * price(spot) + price(spot - h)) / h ** 2, rel=1e-3)
    e = 1e-5
    fd_theta = -(price(spot, YEARS + e) - price(spot, YEARS - e)) / (2 * e) / 365   # value change per calendar day
    assert fwd.theta_per_day(spot, atm, YEARS, VOL, side) == pytest.approx(fd_theta, rel=1e-3)
    assert fwd.level_of(fwd.underlying(spot)) == pytest.approx(spot)


def test_chain_forward_reads_the_chain_parity_value_of_the_same_expiry_only():
    spot, fwd, _, _ = _chain("NIFTY")
    chain = {"expiry": "2026-11-24", "iv_spot": fwd * math.exp(-RATE * YEARS)}
    got = of.chain_forward(chain, expiry=date(2026, 11, 24), spot=spot, years=YEARS, rate=RATE)
    assert got.basis == of.FORWARD_PARITY and got.forward == pytest.approx(fwd)
    other = of.chain_forward(chain, expiry=date(2026, 12, 1), spot=spot, years=YEARS, rate=RATE)
    assert other.basis == of.FORWARD_SPOT


def test_one_parity_forward_serves_market_data_surface_and_fo_iv():
    from backtest.quant import surface
    from backtest.tools import fo_iv
    from market_data.options import RISK_FREE_RATE, parity_spot
    spot, fwd, _, pairs = _chain("NIFTY")
    assert parity_spot(pairs, YEARS, spot) == pytest.approx(
        round(of.parity_forward(pairs, YEARS, RISK_FREE_RATE, near=spot)["forward"] * math.exp(-RISK_FREE_RATE * YEARS), 2))
    quotes = [{"strike": k, "side": s, "mid": v} for k, c, p in pairs for s, v in (("CE", c), ("PE", p))]
    assert surface.parity_forward(quotes, YEARS, RATE)["forward"] == pytest.approx(fwd, abs=1e-6)
    assert not hasattr(surface, "PARITY_STRIKES")                              # one copy: option_facts.PARITY_STRIKES
    assert "parity_forward" in fo_iv.forwards.__code__.co_names


# ── the idea engine's display reads: the Ask-about-a-contract card and the option guide ─────────────────────────────
NOW = datetime(2026, 11, 17, 10, 0, tzinfo=of.IST)
CFG = {"model": {"risk_free_rate": RATE, "iv_min_pct": 1, "iv_max_pct": 300}}


def test_ask_contract_greeks_use_the_forward_and_say_their_basis():
    spot, _, atm, pairs = _chain("BANKNIFTY")
    expiry = date(2026, 11, 25)
    years = of.years_between(NOW, expiry, index=True)
    fwd = of.option_forward(spot=spot, years=years, rate=RATE, pairs=pairs)   # this test's own forward at its own clock
    last = of.bs_price(fwd.underlying(spot), atm, years, VOL, RATE, "CE")
    new = ask_contract.greeks(spot=spot, strike=atm, side="CE", last=last, expiry=expiry, now=NOW, cfg=CFG,
                              underlying="BANKNIFTY", parity_spot=fwd.underlying(spot))
    assert new["iv_pct"] == 15.0 and "put-call parity" in new["price_basis"]
    old = ask_contract.greeks(spot=spot, strike=atm, side="CE", last=last, expiry=expiry, now=NOW, cfg=CFG,
                              underlying="BANKNIFTY")
    assert old["iv_pct"] != 15.0 and old["price_basis"].startswith("approximate")
    # the "if it moves" line: the level at which the option is worth its last price is the index now
    assert ask_contract._level_for(last, spot, atm, "CE", {**new, "last": last}) == pytest.approx(spot, abs=0.05)


def test_option_guide_reprices_on_the_chain_forward_its_iv_was_solved_on():
    spot, _, atm, pairs = _chain("NIFTY")
    expiry = date(2026, 11, 24)
    years = of.years_between(NOW, expiry, index=True)
    fwd = of.option_forward(spot=spot, years=years, rate=RATE, pairs=pairs)
    mid = of.bs_price(fwd.underlying(spot), atm, years, VOL, RATE, "CE")
    leg = {"bid": mid - 0.5, "ask": mid + 0.5, "last": mid, "mid": mid, "two_sided": True, "iv_pct": VOL * 100,
           "iv_ok": True, "oi": 1e6, "volume": 1e6}
    cfg = {**CFG, "holidays": set(), "costs": of.load_config()["costs"]}
    args = (atm, "CE", leg, spot, spot, spot - 100, NOW, expiry, NOW, 75.0, cfg)
    new = option_guide._modelled(*args, symbol="NIFTY", iv_spot=fwd.underlying(spot))
    old = option_guide._modelled(*args, symbol="NIFTY")
    assert new["delta"] == pytest.approx(fwd.delta(spot, atm, years, VOL, "CE"))
    assert "put-call parity" in new["price_basis"] and old["price_basis"].startswith("approximate")
    assert abs(new["modelled_exit_premium"] - old["modelled_exit_premium"]) > 1      # Rs 10.6 x delta on the old basis

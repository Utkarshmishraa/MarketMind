"""T-3785: the one pricer (shared.contracts.option_facts) against published textbook values and its own identities: Black-Scholes
S=100, K=100, T=1, r=5 %, sigma=20 % (Hull, Options, Futures and Other Derivatives: call 10.4506, put 5.5735, call delta 0.6368,
call theta -6.4140 a year), put-call parity, the Black-76 form, the implied-volatility round trip across moneyness and expiry,
and the Greeks against finite differences. Pure maths on fixed inputs: no clock, no data, no network."""
from __future__ import annotations

import math

import pytest

from shared.contracts import option_facts as of

S, K, T, R, SIGMA = 100.0, 100.0, 1.0, 0.05, 0.20


def test_textbook_prices_and_greeks():
    assert of.bs_price(S, K, T, SIGMA, R, "CE") == pytest.approx(10.4506, abs=5e-5)
    assert of.bs_price(S, K, T, SIGMA, R, "PE") == pytest.approx(5.5735, abs=5e-5)
    assert of.bs_delta(S, K, T, SIGMA, R, "CE") == pytest.approx(0.6368, abs=5e-5)
    assert of.bs_delta(S, K, T, SIGMA, R, "PE") == pytest.approx(0.6368 - 1.0, abs=5e-5)
    assert of.bs_gamma(S, K, T, SIGMA, R) == pytest.approx(0.018762, abs=5e-7)
    assert of.bs_vega(S, K, T, SIGMA, R) == pytest.approx(37.524, abs=5e-4)          # per 1.00 of volatility
    assert of.bs_theta_per_day(S, K, T, SIGMA, R, "CE") * of.DAYS_PER_YEAR == pytest.approx(-6.4140, abs=5e-4)
    assert of.bs_theta_per_day(S, K, T, SIGMA, R, "PE") * of.DAYS_PER_YEAR == pytest.approx(-1.6579, abs=5e-4)


@pytest.mark.parametrize("strike", [70.0, 90.0, 100.0, 112.0, 140.0])
@pytest.mark.parametrize("years", [2 / 365, 30 / 365, 1.0])
def test_put_call_parity_and_the_black_76_form(strike, years):
    call, put = (of.bs_price(S, strike, years, SIGMA, R, side) for side in ("CE", "PE"))
    assert call - put == pytest.approx(S - strike * math.exp(-R * years), abs=1e-9)
    forward = S * math.exp(R * years)       # Black-76 on the forward is Black-Scholes on the spot
    for side, value in (("CE", call), ("PE", put)):
        assert of.black76_price(forward, strike, years, SIGMA, R, side) == pytest.approx(value, abs=1e-9)


@pytest.mark.parametrize("side", ["CE", "PE"])
@pytest.mark.parametrize("strike", [80.0, 95.0, 100.0, 105.0, 125.0])
@pytest.mark.parametrize("years,vol", [(3 / 365, 0.12), (30 / 365, 0.25), (1.0, 0.45)])
def test_implied_volatility_round_trip(side, strike, years, vol):
    price = of.bs_price(S, strike, years, vol, R, side)
    solved = of.implied_vol(price, S, strike, years, R, side)
    if solved is None:      # a price that is only its intrinsic value carries no volatility (deep in the money, short expiry)
        assert price - of.bs_price(S, strike, years, 0.011, R, side) < 1e-9
    else:
        assert of.bs_price(S, strike, years, solved, R, side) == pytest.approx(price, abs=1e-8)


def test_a_price_outside_the_band_or_an_expired_contract_has_no_implied_volatility():
    assert of.implied_vol(0.1, S, K, T, R, "CE") is None               # below the price at the lowest volatility (1 %)
    assert of.implied_vol(S, S, K, T, R, "CE") is None                   # above the price at the highest volatility
    assert of.implied_vol(10.45, S, K, 0.0, R, "CE") is None             # expired


@pytest.mark.parametrize("side", ["CE", "PE"])
def test_the_greeks_match_central_finite_differences(side):
    h, hv = 1e-3, 1e-5
    price = lambda s=S, v=SIGMA, t=T: of.bs_price(s, K, t, v, R, side)   # noqa: E731
    assert of.bs_delta(S, K, T, SIGMA, R, side) == pytest.approx((price(s=S + h) - price(s=S - h)) / (2 * h), rel=1e-6)
    assert of.bs_gamma(S, K, T, SIGMA, R) == pytest.approx((price(s=S + h) - 2 * price() + price(s=S - h)) / h ** 2, rel=1e-4)
    assert of.bs_vega(S, K, T, SIGMA, R) == pytest.approx((price(v=SIGMA + hv) - price(v=SIGMA - hv)) / (2 * hv), rel=1e-6)
    day = 1 / of.DAYS_PER_YEAR      # theta is the change in price as a calendar day passes
    assert of.bs_theta_per_day(S, K, T, SIGMA, R, side) == pytest.approx(price(t=T - day) - price(), rel=2e-3)


def test_the_forward_carry_yield_reprices_the_same_option():
    """OptionForward: a forward below the spot at the rate carries a yield q; its underlying value e^(-qT) S is the spot-like input
    that makes Black-Scholes equal Black-76 on that forward."""
    forward = of.OptionForward(S * math.exp((R - 0.02) * T), S, T, R, of.FORWARD_PARITY)
    assert forward.carry_yield == pytest.approx(0.02)
    assert forward.underlying(S) == pytest.approx(S * math.exp(-0.02))
    assert of.bs_price(forward.underlying(S), K, T, SIGMA, R, "CE") == pytest.approx(
        of.black76_price(forward.forward, K, T, SIGMA, R, "CE"), abs=1e-9)
    assert forward.level_of(forward.underlying(S)) == pytest.approx(S)

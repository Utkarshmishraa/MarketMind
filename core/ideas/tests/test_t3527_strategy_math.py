"""T-3527: the strategy math engine (shared.contracts.strategy_math): exact payoffs, Black-Scholes-Merton mark to market,
IV solver states, Greeks per session, stress, stale labels and the basket margin read. Pure: fixed clock, the committed
session schedule, an httpx MockTransport for market-data; no Kite, no network, no orders."""
from __future__ import annotations

import math
from datetime import date, datetime, timedelta

import httpx
import pytest

import shared.session
from shared.contracts import market_data_client
from shared.contracts import option_facts as of
from shared.contracts import strategy_math as sm
from shared.contracts.kite_api_catalogue import CALCULATION_LEGS
from shared.contracts.strategy_math import UNLIMITED, Leg, Quote
from shared.observability import service_token
from shared.session import IST

EXPIRY = date(2026, 11, 17)                       # a NIFTY weekly (Tuesday)
FRIDAY = datetime(2026, 11, 13, 11, 0, tzinfo=IST)
RATE, Q = 0.0552, 0.0


def ce(side, strike, price, **kw):
    return Leg("CE", side, price, strike=strike, expiry=EXPIRY, **kw)


def pe(side, strike, price, **kw):
    return Leg("PE", side, price, strike=strike, expiry=EXPIRY, **kw)


# ── payoff at expiry: exact numbers ──────────────────────────────────────────────────────────────────────────────
def test_bull_call_debit_80_loses_80_makes_120_breaks_even_at_25080():
    p = sm.payoff([ce("BUY", 25000, 150), ce("SELL", 25200, 70)])
    assert (p["net"], p["net_premium"], p["max_loss"], p["max_profit"]) == ("DEBIT", 80, 80, 120)
    assert p["breakevens"] == [25080] and p["max_loss_at"] == [0.0, 25000.0] and p["max_profit_at"] == [25200.0]


def test_lot_size_scales_the_rupees_and_per_unit_stays():
    p = sm.payoff([ce("BUY", 25000, 150, lot_size=75), ce("SELL", 25200, 70, lot_size=75)])
    assert (p["max_loss"], p["max_profit"], p["net_premium"]) == (6000, 9000, 6000)
    assert p["unit_quantity"] == 75 and p["per_unit"] == {"net_premium": 80, "max_profit": 120, "max_loss": 80}
    assert p["breakevens"] == [25080]


@pytest.mark.parametrize("legs,net,max_profit,max_loss,breakevens", [
    ([pe("BUY", 25000, 140), pe("SELL", 24800, 60)], "DEBIT", 120, 80, [24920]),          # bear put
    ([pe("SELL", 25000, 140), pe("BUY", 24800, 60)], "CREDIT", 80, 120, [24920]),         # bull put
    ([ce("SELL", 25000, 150), ce("BUY", 25200, 70)], "CREDIT", 80, 120, [25080]),         # bear call
    ([pe("BUY", 24600, 20), pe("SELL", 24800, 50), ce("SELL", 25200, 55), ce("BUY", 25400, 25)],
     "CREDIT", 60, 140, [24740, 25260]),                                                  # iron condor
    ([ce("BUY", 25000, 200), pe("BUY", 25000, 180)], "DEBIT", UNLIMITED, 380, [24620, 25380]),   # long straddle
    ([ce("SELL", 25000, 200), pe("SELL", 25000, 180)], "CREDIT", 380, UNLIMITED, [24620, 25380]),  # short straddle
    ([ce("SELL", 25000, 100)], "CREDIT", 100, UNLIMITED, [25100]),                        # naked short call
])
def test_vertical_condor_straddle_and_short_call(legs, net, max_profit, max_loss, breakevens):
    p = sm.payoff(legs)
    assert (p["net"], p["max_profit"], p["max_loss"], p["breakevens"]) == (net, max_profit, max_loss, breakevens)


def test_ratio_spread_one_by_two_is_unlimited_above_with_exact_breakevens():
    p = sm.payoff([ce("BUY", 25000, 150, lot_size=75, lots=1), ce("SELL", 25200, 70, lot_size=75, lots=2)])
    assert p["net_premium"] == 750 and p["slope_above_highest_strike"] == -75
    assert p["max_loss"] == UNLIMITED and p["max_profit"] == 14250 and p["per_unit"]["max_profit"] == 190
    assert p["breakevens"] == [25010, 25390] and p["unit_quantity"] == 75


def test_futures_and_equity_legs():
    protective = sm.payoff([Leg("FUT", "BUY", 25000, expiry=EXPIRY, lot_size=75),
                            pe("BUY", 24900, 100, lot_size=75)])
    assert protective["max_profit"] == UNLIMITED and protective["max_loss"] == 200 * 75
    assert protective["breakevens"] == [25100] and protective["net_premium"] == 7500
    covered = sm.payoff([Leg("EQ", "BUY", 1000, lots=500), ce("SELL", 1050, 20, lot_size=500)])
    assert covered["max_profit"] == 500 * 70 and covered["max_loss"] == 500 * 980 and covered["breakevens"] == [980]


def test_legs_of_different_expiries_have_no_single_payoff():
    later = Leg("CE", "BUY", 200, strike=25000, expiry=EXPIRY + timedelta(days=7))
    p = sm.payoff([ce("SELL", 25000, 150), later])
    assert "payoff" in p["unavailable"] and "max_loss" not in p


def test_curve_holds_the_kinks_and_the_breakeven():
    points = sm.curve([ce("BUY", 25000, 150), ce("SELL", 25200, 70)], 25100.0, range_pct=2.0, points=5)
    spots = [pt["spot"] for pt in points]
    assert {25000.0, 25080.0, 25200.0} <= set(spots) and spots == sorted(spots)
    assert dict((pt["spot"], pt["pnl"]) for pt in points)[25080.0] == 0


def test_bad_legs_are_refused():
    with pytest.raises(ValueError):
        Leg("CE", "BUY", 10, expiry=EXPIRY)                 # no strike
    with pytest.raises(ValueError):
        Leg("XX", "BUY", 10)
    with pytest.raises(ValueError):
        Leg("FUT", "SELL", 10)                              # no expiry


# ── Black-Scholes-Merton and the IV solver ───────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("q", [0.0, 0.012])
def test_put_call_parity(q):
    s, k, t, v = 25040.0, 25000.0, 4 / 365, 0.14
    c = sm.bsm_price(s, k, t, v, RATE, q, "CE")
    p = sm.bsm_price(s, k, t, v, RATE, q, "PE")
    assert c - p == pytest.approx(s * math.exp(-q * t) - k * math.exp(-RATE * t), abs=1e-8)


@pytest.mark.parametrize("side,strike,q", [("CE", 25200, 0.0), ("PE", 24800, 0.0), ("CE", 24500, 0.015),
                                          ("PE", 25600, 0.015)])
def test_iv_round_trip(side, strike, q):
    price = sm.bsm_price(25000.0, strike, 10 / 365, 0.173, RATE, q, side)
    solved = sm.solve_iv(price, 25000.0, strike, 10 / 365, RATE, q, side)
    assert solved["state"] == "SOLVED" and solved["iv"] == pytest.approx(0.173, abs=1e-9)


def test_iv_solver_states():
    t = 5 / 365
    assert sm.solve_iv(10.0, 25000, 24000, t, RATE, Q, "CE")["state"] == "BELOW_INTRINSIC"
    assert sm.solve_iv(25001.0, 25000, 24000, t, RATE, Q, "CE")["state"] == "ABOVE_UPPER_BOUND"
    assert sm.solve_iv(20000.0, 25000, 25000, t, RATE, Q, "CE")["state"] == "OUTSIDE_BAND"   # needs > 300 %
    assert sm.solve_iv(10.0, 25000, 25000, 0.0, RATE, Q, "CE")["state"] == "EXPIRED"
    assert sm.solve_iv(float("nan"), 25000, 25000, t, RATE, Q, "CE")["state"] == "BAD_INPUT"
    assert sm.solve_iv(10.0, 25000, 24000, t, RATE, Q, "CE")["iv"] is None


def test_black76_off_a_future_is_carry_equal_to_rate():
    f, k, t, v = 25100.0, 25000.0, 0.05, 0.15
    assert sm.bsm_price(f, k, t, v, RATE, RATE, "CE") == pytest.approx(of.black76_price(f, k, t, v, RATE, "CE"),
                                                                       abs=1e-9)


# ── mark to market, Greeks per session, stale labels ─────────────────────────────────────────────────────────────
def _fresh(price, seconds=30):
    return Quote(price, FRIDAY - timedelta(seconds=seconds))


def _bull_call(quote_age=30):
    return [ce("BUY", 25000, 150, lot_size=75, quote=_fresh(160.0, quote_age)),
            ce("SELL", 25200, 70, lot_size=75, quote=_fresh(75.0, quote_age))]


def _mark(legs, under=None, **kw):
    kw.setdefault("rate", RATE)
    kw.setdefault("dividend_yield", Q)
    kw.setdefault("stale_after_seconds", 120)
    kw.setdefault("index", True)
    return sm.mark(legs, under or _fresh(25050.0), FRIDAY, **kw)


def test_greeks_sum_across_legs_and_match_the_value_slope():
    m = _mark(_bull_call())
    assert m["quality"] == "LIVE" and m["greeks_label"] == "MODELLED" and not m["incomplete"]
    for name in ("delta", "gamma", "vega", "theta_session"):
        assert m["totals"][name] == pytest.approx(sum(row[name] for row in m["legs"]), abs=1e-9)
    assert m["totals"]["value"] == 75 * 160 - 75 * 75 and m["totals"]["pnl"] == 75 * (10 - 5)
    # delta = the slope of the model value at the solved IVs
    rows, h = m["legs"], 0.5

    def model(s):
        return sum(r["signed_quantity"] * sm.bsm_price(s, r["strike"], r["years"], r["iv"], RATE, Q, r["kind"])
                   for r in rows)
    assert m["totals"]["delta"] == pytest.approx((model(25050 + h) - model(25050 - h)) / (2 * h), rel=1e-5)
    assert 0 < m["totals"]["delta"] < 75 and m["totals"]["theta_session"] < 0 < m["totals"]["gamma"] + 1


def test_theta_counts_one_session_friday_to_monday():
    sched = shared.session.load()
    later = sm.one_session_later(FRIDAY, sched)
    assert later == datetime(2026, 11, 16, 11, 0, tzinfo=IST)
    assert of.trading_minutes(FRIDAY, later, sched.closed_days(), sched, index=True) == 375   # Fri 11:00-15:30 + Mon 09:15-11:00
    years, clock = sm.years_after_one_session(FRIDAY, EXPIRY, sched, index=True)
    assert clock == "TRADING_MINUTES" and years < sm.years_left(FRIDAY, EXPIRY, sched, index=True)
    thursday = FRIDAY - timedelta(days=1)
    assert of.trading_minutes(thursday, sm.one_session_later(thursday, sched), sched.closed_days(), sched,
                              index=True) == 375
    row = _mark(_bull_call())["legs"][0]
    expected = 75 * (sm.bsm_price(25050, 25000, row["years_after_session"], row["iv"], RATE, Q, "CE")
                     - sm.bsm_price(25050, 25000, row["years"], row["iv"], RATE, Q, "CE"))
    assert row["theta_session"] == pytest.approx(expected, abs=1e-9)
    # the calendar clock would charge three days of decay for the weekend; the session clock charges one session
    calendar = of.years_between(later, EXPIRY, sched, index=True)
    assert row["years_after_session"] > calendar


def test_stale_quote_labels_the_greeks_stale():
    m = _mark(_bull_call(quote_age=300))
    assert m["quality"] == "STALE" and m["greeks_label"] == "MODELLED, STALE INPUT"
    assert all(row["quote_quality"] == "STALE" and row["greeks_label"] == "MODELLED, STALE INPUT" for row in m["legs"])
    stale_under = _mark(_bull_call(), under=Quote(25050.0, None))
    assert stale_under["underlying"]["quality"] == "STALE" and stale_under["greeks_label"] == "MODELLED, STALE INPUT"


def test_off_market_quote_is_last_good_not_stale():
    saturday = datetime(2026, 11, 14, 11, 0, tzinfo=IST)
    legs = [ce("BUY", 25000, 150, quote=Quote(160.0, FRIDAY)), ce("SELL", 25200, 70, quote=Quote(75.0, FRIDAY))]
    m = sm.mark(legs, Quote(25050.0, FRIDAY), saturday, index=True, rate=RATE, dividend_yield=Q, stale_after_seconds=120)
    assert m["quality"] == "OFF_MARKET" and m["greeks_label"] == "MODELLED"
    # T-3578: the underlying's quote time travels with it, so the card can name the last close's day
    assert m["underlying"]["quality"] == "OFF_MARKET" and m["underlying"]["at"] == FRIDAY.astimezone(IST).isoformat()


def test_missing_iv_gives_no_partial_sum_and_a_given_iv_prices_the_leg():
    legs = [ce("BUY", 25000, 150, quote=_fresh(160.0)), ce("SELL", 25200, 70)]   # no quote, no IV on the short leg
    m = _mark(legs)
    assert m["totals"]["delta"] is None and "delta" in m["incomplete"] and m["totals"]["value"] is None
    given = _mark([ce("BUY", 25000, 150, quote=_fresh(160.0)), ce("SELL", 25200, 70, iv=0.15)])
    short = given["legs"][1]
    assert short["price_source"] == "MODEL" and short["iv_state"] == "GIVEN" and given["totals"]["delta"] is not None
    assert given["quality"] == "MISSING" and given["greeks_label"] == "MODELLED, STALE INPUT"


def test_unsolvable_quote_is_named():
    m = _mark([ce("BUY", 24000, 150, quote=_fresh(5.0))])     # under intrinsic
    assert m["legs"][0]["iv_state"] == "BELOW_INTRINSIC" and m["totals"]["delta"] is None


def test_future_leg_is_delta_one():
    m = _mark([Leg("FUT", "BUY", 25000, expiry=EXPIRY, lot_size=75, quote=_fresh(25080.0))])
    assert m["totals"]["delta"] == 75 and m["totals"]["gamma"] == 0 and m["totals"]["pnl"] == 75 * 80


# ── stress ───────────────────────────────────────────────────────────────────────────────────────────────────────
def test_stress_grid_decay_and_gap():
    s = sm.stress(_bull_call(), _fresh(25050.0), FRIDAY, index=True, rate=RATE, dividend_yield=Q, stale_after_seconds=120,
                  moves_pct=[-1.0, 1.0], iv_shifts_points=[-5.0, 5.0], gaps_pct=[-3.0])
    assert len(s["grid"]) == 9 and s["grid"][0] == {"move_pct": 0.0, "iv_shift_points": 0.0, "change": 0.0}
    by = {(g["move_pct"], g["iv_shift_points"]): g["change"] for g in s["grid"]}
    assert by[(1.0, 0.0)] > 0 > by[(-1.0, 0.0)]
    theta = _mark(_bull_call())["totals"]["theta_session"]
    assert s["decay"]["change"] == pytest.approx(theta, abs=1e-6)
    assert s["gaps"][0]["change"] < s["decay"]["change"]


def test_stress_of_a_future_moves_one_for_one():
    s = sm.stress([Leg("FUT", "SELL", 25000, expiry=EXPIRY, lot_size=75, quote=_fresh(25000.0))], _fresh(25000.0),
                  FRIDAY, index=True, rate=RATE, dividend_yield=Q, stale_after_seconds=120, moves_pct=[2.0], iv_shifts_points=[],
                  gaps_pct=[])
    assert {g["move_pct"]: g["change"] for g in s["grid"]}[2.0] == -75 * 500


def test_stress_without_iv_is_unavailable():
    s = sm.stress([ce("BUY", 25000, 150)], _fresh(25050.0), FRIDAY, index=True, rate=RATE, dividend_yield=Q,
                  stale_after_seconds=120)
    assert "stress" in s["unavailable"] and s["grid"] == []


# ── margin: the basket calculation through market-data, never max loss ───────────────────────────────────────────
def _named(legs):
    return [Leg(leg.kind, leg.side, leg.price, lot_size=75, strike=leg.strike, expiry=leg.expiry, exchange="NFO",
                tradingsymbol=f"NIFTY26N17{int(leg.strike)}{leg.kind}") for leg in legs]


def test_margin_legs_are_the_one_basket_format():
    specs, reason, assumed = sm.margin_legs(_named([ce("BUY", 25000, 150), ce("SELL", 25200, 70)]))
    assert reason is None and specs == ["NFO:NIFTY26N1725000CE:BUY:75:NRML:150", "NFO:NIFTY26N1725200CE:SELL:75:NRML:70"]
    assert assumed == ["leg 0: product NRML assumed", "leg 1: product NRML assumed"]
    high = CALCULATION_LEGS[1]   # T-3551: 1 to 50 legs (was 2 to 4)
    assert len(sm.margin_legs(_named([ce("BUY", 25000 + 50 * i, 10) for i in range(5)]))[0]) == 5
    assert sm.margin_legs(_named([ce("BUY", 25000 + 50 * i, 10) for i in range(high + 1)]))[0] is None
    assert sm.margin_legs([ce("BUY", 25000, 150), ce("SELL", 25200, 70)])[0] is None             # no symbol


def test_read_margin_goes_through_market_data_with_the_service_token():
    seen = {}

    def answer(request: httpx.Request) -> httpx.Response:
        seen.update(path=request.url.path, legs=request.url.params.get_list("leg"),
                    caller=request.headers.get("X-MarketMind-Caller"), auth=request.headers.get(service_token.HEADER))
        return httpx.Response(200, json={"initial": 150000.0, "final": 32000.0, "benefit": 118000.0, "legs": [],
                                         "source": "KITE_BASKET_MARGINS", "fetched_at": "x", "basis": "b"})
    legs = _named([ce("BUY", 25000, 150), ce("SELL", 25200, 70)])
    with httpx.Client(transport=httpx.MockTransport(answer)) as client:
        got = sm.read_margin(client, legs)
    assert seen["path"] == market_data_client.BASKET_MARGIN_PATH and len(seen["legs"]) == 2
    assert seen["caller"] == "strategy-math" and seen["auth"]
    assert got["state"] == "ok" and got["final"] == 32000.0 and "not the maximum loss" in got["note"]
    with httpx.Client(transport=httpx.MockTransport(
            lambda r: httpx.Response(503, json={"detail": "SESSION_INVALID"}))) as client:
        failed = sm.read_margin(client, legs)
    assert failed["state"] == "not_read" and "SESSION_INVALID" in failed["reason"]


def test_config_values_are_read():
    cfg = sm.load_config()
    assert cfg["model"]["dividend_yield"] == 0.0 and cfg["risk_free_rate"] > 0
    assert cfg["stress"]["underlying_moves_pct"] == [-3.0, -2.0, -1.0, 1.0, 2.0, 3.0]
    assert cfg["quote_stale_seconds"] == 120.0

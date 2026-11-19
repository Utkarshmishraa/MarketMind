"""T-3771 slice (roadmap Phase 3, design V-17): the scenario tool on the owner's live book. Fails on the old code: there was
no scenario read (only the fixed stress grid, one session of decay at most). Every value is SIMULATED (shaped like the
tracker's stored legs); a fixed clock (Saturday 14 Nov 2026 10:30 IST, off-market: the last good prices, labelled), no
Kite, no network, no orders. The expected figures come from strategy_math's own stress grid and gap rows (the formula the
scenario must equal) and from the Black-Scholes-Merton price written out here."""
from __future__ import annotations

import ast
from datetime import date, datetime, timezone
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from shared.contracts import strategy_math as sm
from trades import portfolio_risk as pr
from trades import scenario
from trades.tests.test_t3528_portfolio_risk import BOOK, CFG, EXPIRY, NOW, R, Q, SPOTS, leg

NIFTY_BOOK = BOOK[:3]


def run(positions, move=0.0, iv=0.0, days=0, **kw):
    return scenario.assess(positions, NOW, move_pct=move, iv_points=iv, days=days, cfg=CFG, **kw)


def legs_of(positions):
    return [pr.to_leg(p)[0] for p in positions]


def stress_of(positions, **kw):
    return sm.stress(legs_of(positions), sm.Quote(SPOTS["NIFTY"], NOW), NOW, index=True, cfg=CFG, **kw)


def test_a_chosen_move_and_iv_change_equal_the_stress_grid_of_the_same_legs():
    out = run(NIFTY_BOOK, move=2.0, iv=5.0)
    grid = stress_of(NIFTY_BOOK, moves_pct=[2.0], iv_shifts_points=[5.0])["grid"]
    expected = next(g["change"] for g in grid if g["move_pct"] == 2.0 and g["iv_shift_points"] == 5.0)
    assert out["totals"]["complete"] and out["totals"]["change"] == pytest.approx(expected, abs=0.05)
    assert out["simulated"] is True and "SIMULATED" in out["label"] and out["ignores"]
    [row] = out["underlyings"]
    assert row["spot_after"] == pytest.approx(SPOTS["NIFTY"] * 1.02, abs=0.01)
    assert sum(l["change"] for l in row["legs"]) == pytest.approx(expected, abs=0.05)


def test_one_session_passing_with_a_gap_equals_the_stress_gap_row():
    out = run(NIFTY_BOOK, move=-2.0, days=1)
    gaps = stress_of(NIFTY_BOOK, gaps_pct=[-2.0])["gaps"]
    expected = next(g["change"] for g in gaps if g["gap_pct"] == -2.0)
    assert out["totals"]["change"] == pytest.approx(expected, abs=0.05)


def test_days_passing_alone_cost_a_bought_option_and_help_a_sold_one_and_zero_choices_change_nothing():
    assert run(NIFTY_BOOK)["totals"]["change"] == pytest.approx(0.0, abs=0.01)
    bought = run([BOOK[0]], days=3)["totals"]["change"]
    sold = run([leg("s1", "NIFTY", strike=25000, side="SELL", ltp=210.0)], days=3)["totals"]["change"]
    assert bought < 0 < sold and bought == pytest.approx(-sold, abs=0.01)
    one = run([BOOK[0]], days=1)["totals"]["change"]
    assert bought < one < 0      # more days cost more


def test_an_option_that_expires_inside_the_days_is_worth_its_payoff_at_the_moved_price():
    short_dated = leg("e1", "NIFTY", strike=25000, ltp=100.0, expiry="2026-11-17")   # 14 Nov Saturday: 3 sessions to the 17th
    out = run([short_dated], move=2.0, days=5)   # 5 sessions pass: it expired on the way
    assert out["totals"]["change"] == pytest.approx(75 * 500.0 - 75 * 100.0, abs=0.5)   # payoff 500 a unit, worth 100 now


def test_a_future_moves_one_for_one_and_days_do_not_change_it():
    fut = leg("f1", "NIFTY", kind="FUTURE", qty=75, avg=25000.0, ltp=25000.0)
    assert run([fut], move=-3.0, days=2)["totals"]["change"] == pytest.approx(-75 * 25000 * 0.03, abs=0.01)


def test_an_unpriced_leg_makes_the_total_unknown_with_its_reason_never_zero():
    no_price = leg("x1", "NIFTY", strike=25000, ltp=None, qty=75)
    out = run([BOOK[0], no_price], move=1.0)
    assert out["totals"]["change"] is None and out["totals"]["complete"] is False and out["totals"]["unknown"]
    assert "No total" in out["lines"][0]["text"]
    stockless = leg("y1", "RELIANCE", strike=1400, qty=500, ltp=31.0, spot=None)
    stockless.pop("underlying_quote")
    out = run([BOOK[0], stockless], move=1.0)
    by = {u["underlying"]: u for u in out["underlyings"]}
    assert by["NIFTY"]["state"] == "ok" and by["NIFTY"]["change"] is not None   # the priced underlying still shows
    assert by["RELIANCE"]["state"] == "unavailable" and by["RELIANCE"]["reason"] and out["totals"]["change"] is None


def test_choices_outside_the_limits_are_refused():
    for kw in ({"move": 50.0}, {"iv": 99.0}, {"days": 99}, {"days": -1}, {"move": float("nan")}):
        with pytest.raises(ValueError):
            run(NIFTY_BOOK, **kw)


def test_the_pricer_is_one_swappable_function(monkeypatch):
    seen = {}

    def fake(legs, quote, now, **kw):
        seen.update(kw)
        return {"unavailable": None, "quality": "LIVE",
                "legs": [{"value_now": 1000.0, "value_after": 1500.0, "iv": 0.2, "years_after": 0.01} for _ in legs]}

    monkeypatch.setattr(scenario, "price_scenario", fake)
    out = run(NIFTY_BOOK, move=1.5, iv=2.0, days=2)
    assert out["totals"]["change"] == pytest.approx(3 * 500.0) and seen["move_pct"] == 1.5 and seen["days"] == 2


def test_the_route_reads_the_open_book_and_refuses_bad_choices_with_422():
    class Clock:
        def now(self):
            return NOW

    class Engine:
        clock = Clock()

        def open_positions(self, now, accounts=None):
            return list(NIFTY_BOOK)

        def fallbacks(self, positions, roots, now):
            return {}

    app = FastAPI()
    app.include_router(scenario.scenario_router(Engine()))
    client = TestClient(app)
    got = client.get(scenario.ROUTE, params={"move": 2, "iv": 5, "days": 0}).json()
    assert got["totals"]["change"] == pytest.approx(run(NIFTY_BOOK, move=2.0, iv=5.0)["totals"]["change"], abs=0.01)
    assert got["inputs"]["limits"] == scenario.LIMITS
    assert client.get(scenario.ROUTE, params={"move": 80}).status_code == 422
    assert client.get(scenario.ROUTE, params={"days": 1.5}).status_code == 422
    assert client.get(scenario.ROUTE, params={"account": "zzz"}).status_code == 422
    assert client.post(scenario.ROUTE).status_code == 405   # read only


def test_the_module_never_calls_an_order_method():
    tree = ast.parse(Path(scenario.__file__).read_text(encoding="utf-8"))
    called = {n.func.attr if isinstance(n.func, ast.Attribute) else getattr(n.func, "id", "")
              for n in ast.walk(tree) if isinstance(n, ast.Call)}
    assert not called & {"place_order", "modify_order", "cancel_order"}

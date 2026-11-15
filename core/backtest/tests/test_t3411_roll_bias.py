"""T-3411 part 2: the continuous futures reader measures each roll on NSE's dated contracts (the F&O store) and adjusts every NSE-confirmed
split / bonus day; ``backtest.tools.roll_bias_study`` measures Kite's roll bias against those contracts.

Old code: the roll step was referenced to the cash close (the step day took the CASH return: the day's basis change and an ex-dividend drop
were removed with the stitch), and an NSE adjustment day the detector missed was not adjusted. SIMULATED bars only; no Kite, no network."""
from __future__ import annotations

from collections import namedtuple
from datetime import date

from backtest.core import continuous, load_config, nse_adjustments as nse
from backtest.tools import roll_bias_study as rbs
from test_t3411_continuous_futures_study import bars, weekdays

NB = namedtuple("NB", "open high low close")
NONE = {"days": {}, "spans": {}}


def contracts(days, front_expiry, next_expiry, front, nxt):
    """{expiry: {session: bar}} of two SIMULATED NSE contracts with the given closes (None: no bar)."""
    return {e: {d: NB(c, c, c, c) for d, c in zip(days, closes) if c is not None}
            for e, closes in ((front_expiry, front), (next_expiry, nxt))}


def setup():
    """10 sessions; Kite holds the front contract on 0-4 and the next one from 5 (it rolls on session 5). The next contract trades
    0.5 % over the front; session 5's own move of the next contract is +1 %, the cash moves +0.2 % that day."""
    days = weekdays(date(2019, 3, 22), 10)
    front = [100.0, 100.2, 100.1, 100.3, 100.4, None, None, None, None, None]
    nxt = [round(c * 1.005, 6) for c in front[:5]] + [None] * 5
    nxt[5] = nxt[4] * 1.01
    for i in range(6, 10):
        nxt[i] = nxt[i - 1] * 1.001
    kite = front[:5] + nxt[5:]
    cash = [99.9, 100.1, 100.0, 100.2, 100.3, 100.3 * 1.002, None, None, None, None]
    for i in range(6, 10):
        cash[i] = cash[i - 1] * 1.001
    return days, kite, cash, contracts(days, date(2019, 3, 28), date(2019, 4, 25), front, nxt)


def test_the_held_contract_is_matched_at_kites_own_adjustment_factor():
    days, kite, _, dated = setup()
    halved = bars(days, [c / 2 for c in kite])                    # a stock series Kite back-adjusted for a later 1:1 bonus
    held = continuous.held_contracts(halved, dated)
    assert [held[d][0] for d in days] == [date(2019, 3, 28)] * 5 + [date(2019, 4, 25)] * 5
    assert held[days[0]][3] and not any(held[d][3] for d in days[1:])   # the first session sets the factor, no later break


def test_a_roll_is_measured_on_the_new_contracts_own_move_not_the_cash_move(monkeypatch):
    monkeypatch.setattr(nse, "load", lambda path=None: NONE)
    days, kite, cash, dated = setup()
    model = load_config()["engine"]["modelled"]
    out = continuous.adjust("NIFTY", bars(days, kite), bars(days, cash), model, dated=dated)
    adj = {b.session: b.close for b in out["bars"]}
    assert abs(adj[days[5]] / adj[days[4]] - 1.01) < 1e-9        # the contract's own +1 %, the stitch's +0.5 % gone
    assert out["adjustment"]["roll_steps_dated"] == 1 and out["adjustment"]["roll_steps_spot"] == 0
    spot = continuous.adjust("NIFTY", bars(days, kite), bars(days, cash), model)   # no store: the old spot-referenced step
    adj = {b.session: b.close for b in spot["bars"]}
    assert abs(adj[days[5]] / adj[days[4]] - 1.002) < 1e-9


def test_an_nse_confirmed_day_the_detector_missed_is_adjusted(monkeypatch):
    days = weekdays(date(2019, 5, 1), 40)
    model = load_config()["engine"]["modelled"]
    fut = [100.5] * 20 + [100.5 * 0.97] * 20                     # a 3 % step: under the detector's 4 % threshold
    step_day = days[20]
    monkeypatch.setattr(nse, "load", lambda path=None: {"days": {"ABC": [{"day": step_day.isoformat()}]}, "spans": {}})
    got = continuous.adjust("ABC", bars(days, fut), bars(days, [100.0] * 40), model)
    assert got["adjustment"]["nse_days_added"] == [step_day.isoformat()]
    assert abs(got["bars"][19].close - got["bars"][20].close) < 1e-9
    assert nse.confirmed_days("ABC") == [step_day]


def test_roll_bias_is_the_stitch_against_the_contracts_own_move():
    days, kite, _, dated = setup()
    series = bars(days, kite)
    held = continuous.held_contracts(series, dated)
    got = rbs.rolls(series, held, dated, series)
    assert len(got) == 1 and got[0]["day"] == days[5].isoformat() and got[0]["new_expiry"] == "2019-04-25"
    assert abs(got[0]["bias_pct"] - 0.5) < 1e-3                  # the next contract's 0.5 % premium the stitch adds
    assert abs(got[0]["reader_residual_pct"] - 0.5) < 1e-3       # an unadjusted series keeps all of it
    assert rbs.summary([0.2, 0.4, None])["median_pct"] == 0.3

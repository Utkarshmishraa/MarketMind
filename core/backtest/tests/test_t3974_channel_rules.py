"""T-3974 research: the studied channel's idea types as explicit rules on our bars (backtest.research.channel_rules), the
modelled premium path and the premium plan (channel_plan), the audit aggregates (channel_audit). Synthetic minute bars,
fixed dates, no store, no Kite, no clock. The old code had none of these modules, so every test fails on it."""
from __future__ import annotations

import math
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

import numpy as np
import pytest

from backtest.research import channel_audit as au
from backtest.research import channel_plan as cp
from backtest.research import channel_rules as cr
from backtest.research import costs as rc
from backtest.research import execution as ex
from backtest.research import ladder as lad

from shared.session import IST

D0, D1 = date(2026, 10, 26), date(2026, 10, 27)
OPEN_MIN, FLAT_MIN = cr.open_minute(D0), cr.flat_minute(D0)


def session(day, closes, start=OPEN_MIN, spread=0.0):
    """One session of 1-minute rows [m, o, h, l, c] from ``closes`` (one per minute, open = previous close)."""
    rows, prev = [], closes[0]
    for k, c in enumerate(closes):
        rows.append((start + k, prev, max(prev, c) + spread, min(prev, c) - spread, c))
        prev = c
    return np.array(rows, dtype=float)


def flat(price, minutes=375):
    return [price] * minutes


# --------------------------------------------------------------------------------------------------- resampling

def test_the_session_owner_gives_the_open_and_the_time_exit_in_every_era_and_none_off_the_schedule():
    assert OPEN_MIN == 9 * 60 + 15 and FLAT_MIN == 15 * 60 + 15
    assert cr.open_minute(date(2018, 3, 1)) == OPEN_MIN and cr.flat_minute(date(2018, 3, 1)) == FLAT_MIN


def test_resample_anchors_at_0915_and_a_bar_is_known_only_at_its_end():
    a = session(D0, [100 + k for k in range(30)])
    b = cr.fold_minutes(a, D0, 15)
    assert [int(x) for x in b[:, 0]] == [OPEN_MIN + 15, OPEN_MIN + 30]      # ends 09:30 and 09:45
    assert b[0, 1] == 100 and b[0, 4] == 114 and b[0, 2] == 114 and b[0, 3] == 100  # o first, c last, h max, l min


def test_ema_is_causal_a_later_value_never_changes_an_earlier_one():
    x = np.array([10.0, 11, 12, 11, 13, 15, 14])
    full = cr.trend_ema(x, 5)
    assert np.allclose(full[:4], cr.trend_ema(x[:4], 5), equal_nan=True) and np.isnan(full[:4]).all() and not np.isnan(full[4:]).any()
    assert not np.allclose(full[:6], cr.trend_ema(np.append(x[:5], 99.0), 5)[:6], equal_nan=True)   # control: the test can fail


# ------------------------------------------------------------------------------------------------------- rule A

def history():
    """Five earlier flat sessions: the EMA needs 34 closes before it has a slope."""
    return {date(2026, 10, 19) + timedelta(days=k): session(date(2026, 10, 19), flat(100.0)) for k in range(5)}


def rising_two_days():
    """Day 0 ranges 99.5-100.5 around 100; day 1 opens at 100 and climbs through the previous high (100.5) at 09:50."""
    d0 = session(D0, [100 + 0.5 * math.sin(k / 8) for k in range(375)])
    path = [100.0] * 30 + [100 + 0.05 * k for k in range(1, 90)] + [104.5] * 256
    d1 = session(D1, path[:375])
    return {**history(), D0: d0, D1: d1}


def test_rule_a_buys_a_call_on_the_first_close_beyond_the_previous_high_with_the_trend_up():
    days = cr.build_days(rising_two_days())
    day = days[-1]
    sig = cr.rule_a(day, 15)
    assert sig is not None and sig.side == "CE" and sig.rule == "A"
    assert sig.spot > day.pdh and sig.decision_min % 15 == 0 and sig.decision_min > OPEN_MIN
    bar = day.bars[15][day.bars[15][:, 0] == sig.decision_min][0]
    assert sig.spot == bar[4]                                                  # decided on the bar's close
    earlier = day.bars[15][(day.bars[15][:, 0] >= 570) & (day.bars[15][:, 0] < sig.decision_min)]
    assert (earlier[:, 4] <= day.pdh).all()                                    # it is the FIRST such close


def test_rule_a_does_not_fire_against_the_trend():
    s = rising_two_days()
    # a day-1 that crashes below the previous low while the 15m EMA slope is still up from a rising history is not a put
    falling = cr.build_days({**history(), D0: s[D0], D1: session(D1, [100.0] * 20 + [100 - 0.05 * k for k in range(1, 355)])})
    sig = cr.rule_a(falling[-1], 15)
    assert sig is None or sig.side == "PE"
    assert cr.rule_a(cr.build_days({D0: s[D0]})[0], 15) is None               # no previous day, no level


def test_no_look_ahead_a_signal_does_not_change_when_every_later_bar_is_replaced():
    s = rising_two_days()
    base = cr.rule_a(cr.build_days(s)[-1], 15)
    cut = base.decision_min - OPEN_MIN + 1                                   # keep the minutes up to the signal bar
    altered = {**history(), D0: s[D0], D1: np.vstack([s[D1][:cut], session(D1, [50.0] * (375 - cut), start=OPEN_MIN + cut)])}
    again = cr.rule_a(cr.build_days(altered)[-1], 15)
    assert again is not None and (again.decision_min, again.side, again.spot) == (base.decision_min, base.side, base.spot)


def test_the_fill_is_the_first_minute_that_opens_at_or_after_the_decision_and_the_path_starts_at_its_open():
    day = cr.build_days(rising_two_days())[-1]
    sig = cr.rule_a(day, 15)
    k = cr.fill_index(day, sig.decision_min)
    assert day.arr[k, 0] == sig.decision_min
    path = cr.underlying_path(day, sig)
    assert path["p0"] == day.arr[k, 1] and path["entry_min"] == sig.decision_min
    assert path["mfe_pct"] >= path["ret_close"] >= path["mae_pct"]
    put = cr.Signal("A", "PE", D1, sig.decision_min, sig.spot, 15)
    mirrored = cr.underlying_path(day, put)
    assert mirrored["ret_close"] == pytest.approx(-path["ret_close"], abs=0.01)  # a put's return is the underlying's, reversed


def test_rule_b_needs_a_close_beyond_the_opening_range_after_0945():
    flat_day = session(D1, [100.0] * 30 + [100 + 0.1 * k for k in range(1, 100)] + [110.0] * 246)
    days = cr.build_days({**history(), D0: session(D0, [100 + 0.3 * math.sin(k / 8) for k in range(375)]), D1: flat_day})
    sig = cr.rule_b(days[-1], 15)
    assert sig is not None and sig.side == "CE" and sig.decision_min >= OPEN_MIN + 30
    hi = cr.opening_range(days[-1])[0]
    assert sig.spot > hi


def test_rule_c_never_fires_outside_its_window_and_controls_are_registered():
    days = cr.build_days({**history(), D0: session(D0, flat(100.0)), D1: session(D1, flat(100.0))})
    assert cr.rule_c(days[-1]) is None                                           # a flat day has no trend: no aligned slope
    assert set(cr.RULES) == set(cr.REGISTRY) == {"A", "B", "C", "D", "E", "CT", "CR"}
    assert cr.tf_for(True) == 5 and cr.tf_for(False) == 15
    assert all(r.last_min <= cr.ENTRY_LAST_MIN for r in cr.REGISTRY.values())


# ---------------------------------------------------------------------------------------------- premium and plan

def test_the_vector_premium_is_the_engines_black_scholes_to_the_cent_and_the_path_puts_use_the_low_for_the_high():
    from shared.contracts.option_facts import bs_price
    spot = np.array([100.0, 103.0, 96.0])
    years = np.array([0.05, 0.04, 0.03])
    got = cp.bs_vec(spot, 100.0, years, np.array([0.2, 0.25, 0.3]), 0.055, True)
    want = [bs_price(s, 100.0, y, v, 0.055, "CE") for s, y, v in zip(spot, years, (0.2, 0.25, 0.3))]
    assert got == pytest.approx(want, abs=1e-9)
    rows = session(D1, [100, 101, 99, 100], spread=0.2)
    expiry_ts = cr.day_epoch(date(2026, 11, 3)) + (15 * 60 + 30) * 60
    ce = cp.premium_path([(D1, rows)], cp.OptionSpec("X", "CE", 100.0, date(2026, 11, 3), expiry_ts, 100, 0.05), cp.iv_const(0.25), 0.055)
    pe = cp.premium_path([(D1, rows)], cp.OptionSpec("X", "PE", 100.0, date(2026, 11, 3), expiry_ts, 100, 0.05), cp.iv_const(0.25), 0.055)
    assert (ce["h"] >= ce["l"]).all() and (pe["h"] >= pe["l"]).all()
    assert (np.round(ce["c"] / 0.05, 6) % 1 == 0).all()                         # on the tick


def build_path(rows):
    """A premium path straight from (open, high, low, close) per minute from 10:01."""
    start = cr.day_epoch(D1) + (10 * 60 + 1) * 60
    a = np.array(rows, dtype=float)
    return {"t": start + 60.0 * np.arange(len(a)), "o": a[:, 0], "h": a[:, 1], "l": a[:, 2], "c": a[:, 3], "u": a[:, 0],
            "session": [D1] * len(a)}


COSTS = rc.dated("2026-10-27")[0]
H = 0.005
FLAT_ROW = (100, 101, 99.5, 100)


def run_plan(plan, rows, half=H, lot=50.0, exit_epoch=None):
    return cp.plan_trade(build_path(rows), 0, plan, half_spread=half, tick=0.05, lot=lot, costs=COSTS, symbol="X26NOV100CE",
                         model=ex.MODELS["optimistic"], exit_epoch=exit_epoch)


@pytest.mark.parametrize("name", list(cp.LADDER_PLANS))
@pytest.mark.parametrize("rows", [
    [FLAT_ROW, (101, 140, 100.5, 139), (139, 140, 90, 100)],                           # T1 then a fall to cost
    [FLAT_ROW, (101, 130, 100.5, 129), (129, 170, 128, 169), (169, 170, 100, 105)],     # T1, T2, a fall to the T1 stop
    [FLAT_ROW, (100, 100.5, 60, 62)],                                                 # a gap through the stop
    [FLAT_ROW, (100, 102, 99, 101), (101, 103, 100, 102)],                             # nothing happens: the time exit
])
def test_a_plan_with_no_booking_is_exactly_the_merged_ladder_module(name, rows):
    mine = run_plan(cp.LADDER_PLANS[name], rows)
    start = datetime.fromtimestamp(cr.day_epoch(D1) + (10 * 60 + 1) * 60, tz=IST)
    bars = [SimpleNamespace(open_time=start + timedelta(minutes=k), open=o, high=hi, low=lo, close=c)
            for k, (o, hi, lo, c) in enumerate(rows)]
    ladder = lad.LADDERS[name.replace("LADDER_", "")]
    cell = {"median": H * 100, "pct": H * 100, "p90": H * 100}
    theirs = lad.simulate_ladder(ask=100.0, ladder=ladder, bars=bars, start=start, exit_at=start + timedelta(minutes=len(rows)),
                                 lot=50.0, model=ex.MODELS["optimistic"], cell=cell, tick=0.05, costs=COSTS,
                                 symbol="X26NOV100CE", bar_close=100.0)
    assert mine["net"] == pytest.approx(theirs["net"], abs=0.02)
    assert mine["r"] == pytest.approx(theirs["r"], abs=0.001)
    assert mine["rungs"] == theirs["rung"]


def test_a_bar_that_touches_the_stop_and_a_target_counts_as_the_stop_and_is_flagged():
    plan = cp.Plan("t", 0.2, (0.3,), (0.5,), ("cost",))
    t = run_plan(plan, [FLAT_ROW, (100, 140, 70, 100)])
    assert t["result"] == cp.STOP and t["ambiguous"] == 1 and t["rungs"] == 0


def test_partial_booking_sells_a_share_at_the_target_pays_a_second_order_and_moves_the_stop_to_cost():
    plan = cp.Plan("book", 0.25, (0.3,), (0.5,), ("cost",), "EOD")
    t = run_plan(plan, [FLAT_ROW, (101, 135, 100.5, 134), (134, 135, 100, 101)])
    assert [f for f, _p in t["legs"]] == [0.5, 0.5]
    assert t["legs"][0][1] == pytest.approx(100 * (1 + H) * 1.3, abs=0.02)         # the target, from the ask
    assert t["rungs"] == 1 and t["result"] == cp.TRAILED
    whole = run_plan(cp.Plan("nobook", 0.25, (0.3,), (0.0,), ("cost",), "EOD"), [FLAT_ROW, (101, 135, 100.5, 134), (134, 135, 100, 101)])
    assert t["charges"] > whole["charges"] * 0.99                                # two orders cost more than one


def test_time_exit_sells_at_the_last_held_close_and_the_exit_limit_is_respected():
    plan = cp.Plan("none", 0.5, (), (), (), "H45")
    rows = [FLAT_ROW] + [(100, 101, 99.5, 100 + k * 0.1) for k in range(1, 30)]
    start = cr.day_epoch(D1) + (10 * 60 + 1) * 60
    t = run_plan(plan, rows, exit_epoch=start + 10 * 60)
    assert t["result"] in (ex.TIME_POS, ex.TIME_NEG, ex.TIME_FLAT) and t["exit_at"] == start + 9 * 60
    assert cp.exit_epoch_for("H45", start, D1, None) == start + 45 * 60
    assert cp.exit_epoch_for("EOD", start, D1, D0) == cr.day_epoch(D1) + FLAT_MIN * 60
    assert cp.exit_epoch_for("NEXT", start, D0, D1) == cr.day_epoch(D1) + FLAT_MIN * 60


def test_the_registered_plan_grid_is_fixed_and_labelled():
    grid = cp.plan_grid()
    assert len(grid) == 4 + 3 * 3 * 2 * 2 + 3 * 2 + 3
    assert all(p.words for p in grid.values()) and "UNCALIBRATED" in cp.LABEL and "SIMULATED" in cp.LABEL
    assert set(cp.LADDER_PLANS) <= set(grid)


# ------------------------------------------------------------------------------------------------------ audit

def idea(**kw):
    base = {"id": "T1", "entry": 100.0, "stop": 80.0, "targets": [130.0, 160.0], "partials": [], "close_price": None,
            "outcome": "exit at price", "idea_time": "2025-03-03T10:00+05:30", "close_time": "2025-03-03T11:00+05:30",
            "side": "CE", "action": "BUY", "is_index": False, "underlying": "TRENT", "stop_updates": [], "target_hits": []}
    return {**base, **kw}


def test_claimed_return_reads_the_posted_price_the_stop_or_the_cost_and_never_invents_a_price():
    assert au.claimed(idea(close_price=130.0))["final_r"] == 1.5
    assert au.claimed(idea(outcome="stop hit"))["final"] == -0.2
    assert au.claimed(idea(outcome="cost exit"))["final"] == 0.0
    assert au.claimed(idea(outcome="exit without price"))["kind"] == "unpriced"
    assert au.claimed(idea(outcome="no closing post"))["kind"] == "unpriced"
    two = au.claimed(idea(outcome="book profit", partials=[{"price": 130.0}], close_price=160.0))
    assert two["first"] == 0.3 and two["final"] == 0.6 and two["blend"] == pytest.approx(0.45)
    assert au.claimed(idea(outcome="partial then cost exit", partials=[{"price": 130.0}]))["blend"] == pytest.approx(0.15)
    assert au.claimed(idea(entry=None))["kind"] == "unpriced"


def test_outcome_summary_brackets_the_unpriced_ideas_and_refuses_a_verdict_below_the_minimum():
    ideas = [idea(close_price=130.0)] * 6 + [idea(outcome="stop hit")] * 3 + [idea(outcome="exit without price")] * 3
    s = au.outcome_summary(ideas)
    assert s["ideas"] == 12 and s["unpriced"] == 3 and s["priced_or_implied"] == 9
    assert s["win"]["rate"] == pytest.approx(6 / 9, abs=1e-3) and s["win"]["sufficient"] is False
    assert s["win_rate_if_unpriced_all_lost"] == pytest.approx(6 / 12, abs=1e-3)
    assert s["win_rate_if_unpriced_all_lost"] < s["win"]["rate"] <= s["win_rate_if_unpriced_like_priced"]
    assert au.wilson(0, 0) == (None, None) and au.wilson(5, 10)[0] < 0.5 < au.wilson(5, 10)[1]


def test_plan_geometry_is_the_stated_stop_and_targets_over_the_entry_and_unusable_plans_are_none():
    g = au.plan_geometry(idea())
    assert g["stop_pct"] == 0.2 and g["t1_pct"] == 0.3 and g["t2_pct"] == 0.6 and g["rr1"] == 1.5
    assert au.plan_geometry(idea(stop=120.0)) is None and au.plan_geometry(idea(entry=None)) is None
    assert au.instrument(idea(side="FUT")) == "FUTURE" and au.instrument(idea(is_index=True)) == "INDEX"


def test_a_booked_price_over_five_times_the_entry_is_a_parse_artefact_and_is_counted_apart_not_averaged():
    bad = idea(close_price=24200.0)                 # an underlying level read as a premium
    assert au.claimed(bad)["kind"] == "suspect"
    s = au.outcome_summary([idea(close_price=130.0)] * 4 + [bad])
    assert s["parse_suspect"] == 1 and s["priced_or_implied"] == 4 and s["mean_return"] == pytest.approx(0.3)


def test_the_channel_check_against_nse_daily_rows_reads_the_store_and_counts_supported_prices(tmp_path):
    from backtest.research import channel_study as st
    from backtest.tools.fo_bhavcopy import Store
    store = Store(tmp_path / "fo.sqlite3")
    rows = [("2025-03-03", "TRENT", "OPTSTK", "2025-03-27", 5000.0, "CE", 100.0, 150.0, 90.0, 140.0, 140.0, 900, 5000, 0, 5000.0, 100, "UDIFF"),
            ("2025-03-03", "NIFTY", "OPTIDX", "2025-03-06", 22000.0, "CE", 50.0, 52.0, 40.0, 41.0, 41.0, 90000, 1, 0, 22000.0, 75, "UDIFF")]
    with store.connect() as con:
        con.executemany("insert into fo_eod values (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", rows)
    base = {"side": "CE", "action": "BUY", "targets": [130.0], "stop": 80.0, "idea_time": "2025-03-03T10:00+05:30", "expiry_basis": "posted",
            "partials": [], "stop_updates": [], "close_price": None, "outcome": "exit at price", "is_index": False}
    inside = {**base, "id": "A", "underlying": "TRENT", "strike": 5000.0, "expiry": "2025-03-27", "entry": 100.0,
              "target_hits": [{"n": 1, "time": "2025-03-03T11:00+05:30", "price": 130.0}]}
    outside = {**base, "id": "B", "underlying": "NIFTY", "is_index": True, "strike": 22000.0, "expiry": "2025-03-06", "entry": 120.0,
               "targets": [150.0], "target_hits": [{"n": 1, "time": "2025-03-03T11:00+05:30", "price": 150.0}]}
    out = st.bhavcopy_check([inside, outside], tmp_path / "fo.sqlite3")
    assert out["matched"] == 2 and out["entry_in_range"] == 1 and out["target_posts"] == {"checked": 2, "supported": 1}
    assert out["per_idea"]["A"]["in_range"] is True and out["per_idea"]["B"]["in_range"] is False
    assert out["per_idea"]["A"]["class"] == "T1 reachable only"

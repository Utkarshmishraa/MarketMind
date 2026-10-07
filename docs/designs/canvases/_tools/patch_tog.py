from pathlib import Path
p = Path(r"C:\DONOTDELETE\MarketMind\mia\orchestrator\tests\test_option_guide.py")
t = p.read_text(encoding="utf-8")


def rep(old, new, count=1):
    global t
    assert t.count(old) == count, (t.count(old), old[:120])
    t = t.replace(old, new)


rep('''    # T-362 / D-006: the rupee budget is the ADVISORY guardrails (off by default); these tests show it switched on
    c["risk"] = {"max_risk_per_trade_rupees": 1500, "max_daily_loss_rupees": 2500}
    c.update(over)
    return c


def guide(direction="BUY", stop=22450.0, entry=22550.0, chain=None, **kw):
    kw.setdefault("cfg", cfg())
    return og.build_guide(chain or chain_fixture(), symbol="NIFTY", direction=direction, entry=entry, stop=stop, now=NOW, **kw)''',
    '''    c.update(over)
    return c


# T-400: the guide's budget is 1R AVAILABLE from the daily budget (design example 3, corrected by review M1): 1R 3,000,
# daily budget 9,000, realised net -2,399.65, open risk 1,653.89 -> remaining 4,946.46 -> 1R available 3,000.
DAY = {"one_r": 3000.0, "daily_budget": 9000.0, "realised_net": -2399.65, "open_risk": 1653.89, "used": 4053.54,
       "remaining": 4946.46, "one_r_available": 3000.0, "unavailable": {}}


def guide(direction="BUY", stop=22450.0, entry=22550.0, chain=None, **kw):
    kw.setdefault("cfg", cfg())
    kw.setdefault("day", DAY)
    return og.build_guide(chain or chain_fixture(), symbol="NIFTY", direction=direction, entry=entry, stop=stop, now=NOW, **kw)''')
rep('''    assert g["budget"]["per_trade"] == 1500 and g["budget"]["effective"] == 1500''',
    '''    assert g["budget"]["one_r"] == 3000 and g["budget"]["effective"] == 3000     # 1R available, no ceiling (T-400)''')
rep('''def test_realised_loss_and_open_risk_shrink_the_budget_never_the_stop():
    g = guide(stop=22545.0, realised_loss=2400.0)
    assert g["budget"]["daily_remaining"] == 100 and g["budget"]["effective"] == 100
    assert row(g, "ATM")["lots_fit"] == 0
    assert g["stop_underlying"] == 22545.0''', '''def test_realised_loss_and_open_risk_shrink_the_budget_never_the_stop():
    day = {**DAY, "realised_net": -7000.0, "open_risk": 1900.0, "used": 8900.0, "remaining": 100.0,
           "one_r_available": 100.0}
    g = guide(stop=22545.0, day=day)
    assert g["budget"]["remaining"] == 100 and g["budget"]["effective"] == 100
    assert row(g, "ATM")["lots_fit"] == 0
    assert g["stop_underlying"] == 22545.0


def test_without_a_daily_budget_no_row_fits_and_the_reason_is_given():
    """Review M3: the old code assumed a clean day (realised 0, open risk 0); now an unknown budget fits nothing."""
    g = guide(stop=22545.0, day={"one_r": 3000.0, "one_r_available": None,
                                 "unavailable": {"used": "Trade Tracker unreachable (ConnectError)"}})
    assert g["budget"]["effective"] is None and "Trade Tracker unreachable" in g["budget"]["reason"]
    assert all(r["fit_status"] == "UNAVAILABLE" for r in g["rows"])


def test_unknown_costs_leave_the_risk_per_lot_unknown_never_gross_plus_zero():
    """Review M3: option_guide.round_trip_costs returned 0.0 for a missing costs table."""
    assert og.round_trip_costs(100.0, 90.0, 65, {}) is None
    g = guide(stop=22545.0, cfg=cfg(costs={}))
    assert all(r["risk_per_lot_at_stop"] is None and r["fit_status"] != "FITS" for r in g["rows"])''')
rep('''def test_theta_cost_to_the_planned_exit_is_the_flat_underlying_decay():
    g = guide(exit_minutes=60)
    T, T1 = 7 / 365, 7 / 365 - 60 / 1440 / 365
    expected = (og.bs_price(22550, 22550, T, 0.14, 0.065, "CE") - og.bs_price(22550, 22550, T1, 0.14, 0.065, "CE")) * 65
    assert row(g, "ATM")["theta_to_exit_rupees"] == pytest.approx(expected, abs=0.6)
    assert 0 < row(g, "ATM")["theta_to_exit_rupees"] < 14.52 * 65                       # an hour costs less than a day''',
    '''def test_theta_cost_to_the_planned_exit_is_the_flat_underlying_decay():
    g = guide(exit_minutes=60)
    T, T1 = 7 / 365, 7 / 365 - 60 / 1440 / 365
    expected = (og.bs_price(22550, 22550, T, 0.14, 0.065, "CE") - og.bs_price(22550, 22550, T1, 0.14, 0.065, "CE")) * 65
    assert row(g, "ATM")["theta_to_exit_rupees_calendar"] == pytest.approx(expected, abs=0.6)
    assert 0 < row(g, "ATM")["theta_to_exit_rupees_calendar"] < 14.52 * 65              # an hour costs less than a day
    # review M4: 15:30-16:30 holds no trading minute, so the trading-time clock loses nothing over that hour
    assert row(g, "ATM")["theta_to_exit_rupees"] == 0


def test_m4_trading_clock_decay_is_about_five_times_the_calendar_clock_on_a_6_dte_option():
    """Review M4 fixture: 6 DTE, 14:05 -> 15:15 (70 min). Wed 7 Oct 14:05 to Tue 13 Oct 15:30 has 1,585 trading minutes
    (85 + 3 x 375 + 375); 70 of them are 4.4 % of the remaining variance against 0.8 % on the calendar clock."""
    c = cfg()
    now = datetime(2026, 10, 7, 14, 5, tzinfo=og.IST)
    end = og.market_schedule.option_expiry_at(date(2026, 10, 13))
    assert og.trading_minutes(now, end, c["holidays"]) == 1585
    facts = og.time_facts(expiry=date(2026, 10, 13), now=now, cfg=c, product="NRML", strike=25000, side="CE",
                          spot=25000, iv_pct=12, lot=65, one_r=3000)
    cal, trd = facts["theta_to_plan_exit_rupees_per_lot_calendar"], facts["theta_to_plan_exit_rupees_per_lot"]
    assert 4.5 <= trd / cal <= 6.5
    assert facts["mis_applies"] is False and "not auto squared off" in facts["mis_note"]


def test_example_6_theta_on_expiry_day_and_the_times_at_14_05():
    """Design example 6 (BS, r 5.2 %, expiry 15:30 from market_schedule.option_expiry_at): 15.33 -> 6.41, Rs 579.35/lot
    = 0.19 R; plan exit 70 min, MIS square-off 81 min, F&O close 95 min. Expiry day: both clocks agree."""
    c = cfg()
    c["model"] = {**c["model"], "risk_free_rate": 0.052}
    now = datetime(2026, 10, 13, 14, 5, tzinfo=og.IST)
    f = og.time_facts(expiry=date(2026, 10, 13), now=now, cfg=c, product="MIS", strike=25000, side="CE", spot=25000,
                      iv_pct=12, lot=65, one_r=3000)
    assert f["model_premium_now"] == 15.33 and f["expires_today"] is True and "EXPIRES TODAY" in f["expiry_note"]
    assert f["theta_to_plan_exit_rupees_per_lot"] == 579.35 and f["theta_to_plan_exit_rupees_per_lot_calendar"] == 579.35
    assert f["theta_to_plan_exit_r"] == 0.19
    assert (f["minutes_to_plan_exit"], f["minutes_to_mis_square_off"], f["minutes_to_fo_close"]) == (70, 81, 95)
    assert f["mis_applies"] is True and f["auto_square_off_charge"] == {"rupees_per_order": 50, "gst_pct": 18}
    # should-fix 10: the 6-day case on the same option_expiry_at convention is Rs 46.04 on the calendar clock
    f6 = og.time_facts(expiry=date(2026, 10, 13), now=datetime(2026, 10, 7, 14, 5, tzinfo=og.IST), cfg=c,
                       product="MIS", strike=25000, side="CE", spot=25000, iv_pct=12, lot=65, one_r=3000)
    assert f6["theta_to_plan_exit_rupees_per_lot_calendar"] == 46.04
    assert f6["theta_per_day_points"] < 0 and "calendar-day" in f6["theta_per_day_label"]


def test_missing_iv_gives_no_theta_but_the_times_still_show():
    f = og.time_facts(expiry=date(2026, 10, 13), now=datetime(2026, 10, 13, 14, 5, tzinfo=og.IST), cfg=cfg(),
                      product="MIS", strike=25000, side="CE", spot=25000, iv_pct=None, lot=65, one_r=3000)
    assert f["theta_to_plan_exit_rupees_per_lot"] is None and "theta" in f["unavailable"]
    assert f["minutes_to_plan_exit"] == 70 and f["minutes_to_fo_close"] == 95


def test_time_facts_hold_no_time_literal_in_python():
    """T-400.7 acceptance: every time comes from config (no 'HH:MM' string in the new Python)."""
    import inspect
    import re
    src = inspect.getsource(og.time_facts) + inspect.getsource(og.trading_minutes)
    assert not re.search(r"['\\"]\\d{1,2}:\\d{2}['\\"]", src)''')
p.write_text(t, encoding="utf-8")
print("ok")

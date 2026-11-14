"""R-092 / T-316, T-319 (trading-day count), T-320: the information-only option selection guide.

Hand calculation behind the Greeks (ATM 22550 call, spot 22550, sigma 14 %, r 6.5 %, T = 7/365 = 0.0191781 years):
  sigma*sqrt(T) = 0.14 * 0.138480 = 0.0193879
  d1 = ((0.065 + 0.14^2/2) * T) / (sigma*sqrt(T)) = (0.0748 * 0.0191781) / 0.0193879 = 0.073991
  d2 = d1 - 0.0193879 = 0.054603
  N(d1) = 0.52949 (call delta); put delta = N(d1) - 1 = -0.47051
  phi(d1) = 0.39785
  call theta/yr = -S*phi(d1)*sigma/(2*sqrt(T)) - r*K*exp(-rT)*N(d2) = -4534.85 - 763.84 = -5298.69
  call theta/day = -5298.69 / 365 = -14.517
  put theta/day  = (-4534.85 + r*K*exp(-rT)*N(-d2)) / 365 = -10.506
"""
from __future__ import annotations

import re
from datetime import date, datetime
from pathlib import Path

import httpx
import pytest
import shared.session
from fastapi import FastAPI
from fastapi.testclient import TestClient

from ideas import option_guide as og
from shared.contracts import option_facts
from ideas.option_guide_router import build_router

NOW = datetime(2026, 10, 6, 15, 30, tzinfo=og.IST)    # 7.0 days before the 13 Oct 15:30 close
LOT = 65


def leg(bid, ask, iv, oi=650000, vol=130000):
    return {"bidprice": bid, "askPrice": ask, "lastPrice": (bid + ask) / 2, "impliedVolatility": iv,
            "openInterest": oi, "totalTradedVolume": vol}


def chain_fixture():
    rows = {
        22450: (None, (125.0, 126.0, 14.4)),
        22500: ((217.0, 218.0, 14.2), (139.0, 140.0, 14.2)),
        22550: ((188.5, 189.5, 14.0), (160.0, 161.0, 14.0)),
        22600: ((163.0, 164.0, 13.8), (184.0, 185.0, 13.8)),
        22650: ((138.5, 139.5, 13.6), None),
    }
    strikes = []
    for k, (ce, pe) in rows.items():
        row = {"strikePrice": k}
        if ce:
            row["CE"] = leg(*ce)
        if pe:
            row["PE"] = leg(*pe)
        strikes.append(row)
    return {"symbol": "NIFTY", "spot_price": 22550.0, "atm_strike": 22550, "strike_step": 50, "lot_size": LOT,
            "expiry": "2026-10-13", "source": "KITE_LIVE", "provider": "KITE", "timestamp": "2026-10-06T15:29:30+05:30",
            "strikes": strikes}


def cfg(**over):
    c = option_facts.load_config()
    c["events"] = []
    c["model"] = {**c["model"], "risk_free_rate": 0.065}   # T-377: the hand-computed oracle values below use 6.5 % (shipped rate is now 5.2 %)
    c.update(over)
    return c


# T-400: the guide's budget is 1R AVAILABLE from the daily budget (design example 3, corrected by review M1): 1R 3,000,
# daily budget 9,000, realised net -2,399.65, open risk 1,653.89 -> remaining 4,946.46 -> 1R available 3,000.
DAY = {"one_r": 3000.0, "daily_budget": 9000.0, "realised_net": -2399.65, "open_risk": 1653.89, "used": 4053.54,
       "remaining": 4946.46, "one_r_available": 3000.0, "unavailable": {}}


def guide(direction="BUY", stop=22450.0, entry=22550.0, chain=None, **kw):
    kw.setdefault("cfg", cfg())
    kw.setdefault("day", DAY)
    return og.build_guide(chain or chain_fixture(), symbol="NIFTY", direction=direction, entry=entry, stop=stop, now=NOW, **kw)


def row(g, position):
    return next(r for r in g["rows"] if r["position"] == position)


# ── Black-Scholes against the hand calculation ───────────────────────────────
def test_delta_and_theta_match_the_hand_calculation():
    T = 7 / 365
    assert option_facts.years_between(NOW, date(2026, 10, 13), index=True) == pytest.approx(T, rel=1e-12)
    assert option_facts.bs_delta(22550, 22550, T, 0.14, 0.065, "CE") == pytest.approx(0.52949, abs=2e-5)
    assert option_facts.bs_delta(22550, 22550, T, 0.14, 0.065, "PE") == pytest.approx(-0.47051, abs=2e-5)
    assert option_facts.bs_theta_per_day(22550, 22550, T, 0.14, 0.065, "CE") == pytest.approx(-14.517, abs=2e-3)
    assert option_facts.bs_theta_per_day(22550, 22550, T, 0.14, 0.065, "PE") == pytest.approx(-10.506, abs=2e-3)
    assert option_facts.bs_price(22550, 22550, T, 0.14, 0.065, "CE") == pytest.approx(188.7115, abs=1e-3)


def test_guide_row_carries_the_modelled_delta_and_theta():
    g = guide()
    atm = row(g, "ATM")
    assert atm["delta"] == pytest.approx(0.5295, abs=5e-4)
    assert atm["theta_day"] == pytest.approx(-14.52, abs=1e-2)
    assert atm["premium_mid"] == 189.0
    assert atm["spread_pct"] == pytest.approx(100 * 1.0 / 189.0, abs=0.01)
    assert atm["oi_lots"] == 10000.0 and atm["volume_lots"] == 2000.0          # units divided by the lot size
    assert atm["lot_size"] == 65 and atm["strike"] == 22550
    assert [r["position"] for r in g["rows"]] == ["ATM-1", "ATM", "ATM+1"]
    assert [r["strike"] for r in g["rows"]] == [22500, 22550, 22600]


def test_option_row_shows_round_trip_cost_and_break_even_in_premium_points():
    atm = row(guide(), "ATM")
    costs = cfg()["costs"]
    assert atm["round_trip_cost_points_at_stop"] == pytest.approx(atm["risk_parts"]["costs"] / LOT, abs=0.02)
    breakeven_cost = option_facts.round_trip_costs(atm["ask"], atm["break_even_premium"], LOT, costs, symbol="NIFTY")
    assert atm["break_even_premium"] - atm["ask"] == pytest.approx(breakeven_cost / LOT, abs=0.01)


def test_put_side_for_a_sell_direction():
    g = guide("SELL", stop=22650.0)
    assert g["option_side"] == "PE"
    atm = row(g, "ATM")
    assert atm["delta"] == pytest.approx(-0.4705, abs=1e-3)
    assert atm["theta_day"] == pytest.approx(-10.51, abs=1e-2)


# ── risk at the technical stop, budget, DOES_NOT_FIT ─────────────────────────
def test_risk_at_the_stop_is_delta_times_move_times_lot_and_does_not_fit():
    g = guide(stop=22450.0)                                   # 100 points technical stop
    atm = row(g, "ATM")
    assert atm["risk_parts"]["delta_times_move"] == round(0.52949 * 100 * 65)      # hand: 0.52949 x 100 x 65 = 3441.7
    assert atm["risk_per_lot_at_stop"] > atm["risk_parts"]["delta_times_move"]     # plus costs and exit slippage
    assert atm["risk_label"] == "MODELLED"
    assert g["budget"]["one_r"] == 3000 and g["budget"]["effective"] == 3000     # 1R available, no ceiling (T-400)
    assert atm["lots_fit"] == 0 and atm["fit_status"] == "DOES_NOT_FIT"
    assert g["stop_underlying"] == 22450.0                    # R-083: the stop is never tightened
    assert any("DOES_NOT_FIT" in note for note in g["notes"])


def test_a_tight_technical_stop_fits_and_the_fit_stays_inside_the_budget():
    g = guide(stop=22545.0)                                   # 5 points: 0.5295 x 5 x 65 = 172 rupees before costs
    for r in g["rows"]:
        if r["fit_status"] == "FITS":
            assert r["lots_fit"] >= 1
            assert r["lots_fit"] * r["risk_per_lot_at_stop"] <= g["budget"]["effective"]    # acceptance (b)
    assert row(g, "ATM")["lots_fit"] >= 1


def test_realised_loss_and_open_risk_shrink_the_budget_never_the_stop():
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
    """Review M3: option_facts.round_trip_costs returned 0.0 for a missing costs table."""
    assert option_facts.round_trip_costs(100.0, 90.0, 65, {}) is None
    g = guide(stop=22545.0, cfg=cfg(costs={}))
    assert all(r["risk_per_lot_at_stop"] is None and r["fit_status"] != "FITS" for r in g["rows"])


def test_theta_cost_to_the_planned_exit_is_the_flat_underlying_decay():
    g = guide(exit_minutes=60)
    T, T1 = 7 / 365, 7 / 365 - 60 / 1440 / 365
    expected = (option_facts.bs_price(22550, 22550, T, 0.14, 0.065, "CE") - option_facts.bs_price(22550, 22550, T1, 0.14, 0.065, "CE")) * 65
    assert row(g, "ATM")["theta_to_exit_rupees_calendar"] == pytest.approx(expected, abs=0.6)
    assert 0 < row(g, "ATM")["theta_to_exit_rupees_calendar"] < 14.52 * 65              # an hour costs less than a day
    # review M4: 15:30-16:30 holds no trading minute, so the trading-time clock loses nothing over that hour
    assert row(g, "ATM")["theta_to_exit_rupees"] == 0


def test_m4_trading_clock_decay_is_about_five_times_the_calendar_clock_on_a_6_dte_option():
    """Review M4 fixture: 6 DTE, 14:05 -> 15:15 (70 min). Wed 7 Oct 14:05 to Tue 13 Oct 15:30 has 1,585 trading minutes
    (85 + 3 x 375 + 375); 70 of them are 4.4 % of the remaining variance against 0.8 % on the calendar clock."""
    c = cfg()
    now = datetime(2026, 10, 7, 14, 5, tzinfo=og.IST)
    end = og.shared.session.option_expiry_at(date(2026, 10, 13), index=True)
    assert option_facts.trading_minutes(now, end, c["holidays"], index=True) == 1585
    facts = option_facts.time_facts(expiry=date(2026, 10, 13), now=now, cfg=c, product="MIS", strike=25000, side="CE",
                          spot=25000, iv_pct=12, lot=65, one_r=3000, underlying="NIFTY")
    cal, trd = facts["theta_to_plan_exit_rupees_per_lot_calendar"], facts["theta_to_plan_exit_rupees_per_lot"]
    assert 4.5 <= trd / cal <= 6.5
    # T-2100: the same contract held NRML is a carried plan: no plan exit, so no theta to it either
    nrml = option_facts.time_facts(expiry=date(2026, 10, 13), now=now, cfg=c, product="NRML", strike=25000, side="CE",
                         spot=25000, iv_pct=12, lot=65, one_r=3000)
    assert nrml["mis_applies"] is False and "not auto squared off" in nrml["mis_note"]
    assert nrml["plan_exit_applies"] is False and nrml["plan_exit_at"] is None
    assert nrml["theta_to_plan_exit_rupees_per_lot"] is None


def test_example_6_theta_on_expiry_day_and_the_times_at_14_05():
    """Design example 6 (BS, r 5.2 %, expiry 15:30 from shared.session.option_expiry_at): 15.33 -> 6.41, Rs 579.35/lot
    = 0.19 R; plan exit 70 min, MIS square-off 81 min, F&O close 95 min. Expiry day: both clocks agree."""
    c = cfg()
    c["model"] = {**c["model"], "risk_free_rate": 0.052}
    now = datetime(2026, 10, 13, 14, 5, tzinfo=og.IST)
    f = option_facts.time_facts(expiry=date(2026, 10, 13), now=now, cfg=c, product="MIS", strike=25000, side="CE", spot=25000,
                      iv_pct=12, lot=65, one_r=3000, underlying="NIFTY")
    assert f["model_premium_now"] == 15.33 and f["expires_today"] is True and "EXPIRES TODAY" in f["expiry_note"]
    assert f["theta_to_plan_exit_rupees_per_lot"] == 579.35 and f["theta_to_plan_exit_rupees_per_lot_calendar"] == 579.35
    assert f["theta_to_plan_exit_r"] == 0.19
    assert (f["minutes_to_plan_exit"], f["minutes_to_mis_square_off"], f["minutes_to_fo_close"]) == (70, 81, 95)
    assert f["mis_applies"] is True and f["auto_square_off_charge"] == {"rupees_per_order": 50, "gst_pct": 18}
    # should-fix 10: the 6-day case on the same option_expiry_at convention is Rs 46.04 on the calendar clock
    f6 = option_facts.time_facts(expiry=date(2026, 10, 13), now=datetime(2026, 10, 7, 14, 5, tzinfo=og.IST), cfg=c,
                       product="MIS", strike=25000, side="CE", spot=25000, iv_pct=12, lot=65, one_r=3000,
                       underlying="NIFTY")
    assert f6["theta_to_plan_exit_rupees_per_lot_calendar"] == 46.04
    assert f6["theta_per_day_points"] < 0 and "calendar-day" in f6["theta_per_day_label"]


def test_missing_iv_gives_no_theta_but_the_times_still_show():
    f = option_facts.time_facts(expiry=date(2026, 10, 13), now=datetime(2026, 10, 13, 14, 5, tzinfo=og.IST), cfg=cfg(),
                      product="MIS", strike=25000, side="CE", spot=25000, iv_pct=None, lot=65, one_r=3000)
    assert f["theta_to_plan_exit_rupees_per_lot"] is None and "theta" in f["unavailable"]
    assert f["minutes_to_plan_exit"] == 70 and f["minutes_to_fo_close"] == 95


def test_time_facts_hold_no_time_literal_in_python():
    """T-400.7 acceptance: every time comes from config (no 'HH:MM' string in the new Python)."""
    import inspect
    import re
    src = inspect.getsource(option_facts.time_facts) + inspect.getsource(option_facts.trading_minutes)
    assert not re.search(r"['\"]\d{1,2}:\d{2}['\"]", src)


def test_costs_follow_costs_yaml_by_hand():
    costs = option_facts.load_config()["costs"]
    # buy 100, sell 110, 65 units: turnover buy 6500, sell 7150, total 13650
    # brokerage 2 x 20 = 40; STT 0.15 % x 7150 = 10.725; exchange 0.03553 % x 13650 = 4.8498; SEBI 10/1e7 x 13650 = 0.01365
    # IPFT 0.01/1e7 x 13650 = 0.0000137; stamp 0.003 % x 6500 = 0.195; GST 18 % x (40 + 4.8498 + 0.01365 + 0.0000137) = 8.0755
    assert option_facts.round_trip_costs(100.0, 110.0, 65, costs) == pytest.approx(63.859, abs=0.01)


# ── unusable data is n/a, never a number ─────────────────────────────────────
@pytest.mark.parametrize("iv", [None, 0, 118.88, 3.0])
def test_missing_or_implausible_iv_gives_na(iv):
    chain = chain_fixture()
    chain["strikes"][2]["CE"]["impliedVolatility"] = iv
    atm = row(guide(chain=chain), "ATM")
    assert atm["delta"] is None and atm["theta_day"] is None and atm["risk_per_lot_at_stop"] is None   # acceptance (c)
    assert atm["lots_fit"] is None and atm["fit_status"] == "UNAVAILABLE"
    assert "IV_OR_QUOTE_UNUSABLE" in atm["flags"] and atm["iv_pct"] is None


def test_one_sided_quote_gives_na():
    chain = chain_fixture()
    chain["strikes"][2]["CE"]["bidprice"] = 0
    atm = row(guide(chain=chain), "ATM")
    assert atm["delta"] is None and atm["premium_mid"] is None and atm["fit_status"] == "UNAVAILABLE"


def test_a_strike_missing_from_the_chain_is_shown_not_invented():
    chain = chain_fixture()
    chain["strikes"] = [r for r in chain["strikes"] if r["strikePrice"] != 22600]
    r = row(guide(chain=chain), "ATM+1")
    assert r["present_in_chain"] is False and r["delta"] is None and r["premium_mid"] is None


def test_wrong_side_stop_and_incomplete_chain_are_refused_with_a_reason():
    assert guide(stop=22600.0)["reason"] == "STOP_ON_WRONG_SIDE_OF_ENTRY" and guide(stop=22600.0)["available"] is False
    assert guide("SELL", stop=22500.0)["reason"] == "STOP_ON_WRONG_SIDE_OF_ENTRY"
    broken = chain_fixture()
    broken.pop("lot_size")
    assert guide(chain=broken)["reason"] == "CHAIN_INCOMPLETE"
    assert guide(expiry_requested="2026-10-19")["reason"] == "CHAIN_EXPIRY_DIFFERS_FROM_REQUEST"


def test_a_closed_market_source_is_labelled_not_live():
    chain = chain_fixture()
    chain["source"] = "KITE_CLOSED"
    g = guide(chain=chain)
    assert g["live"] is False and any("not live" in n for n in g["notes"])
    assert g["information_only"] is True and "not a recommendation" in g["disclaimer"]


# ── trading days (T-319 code part) ───────────────────────────────────────────
def test_a_friday_pick_on_the_tuesday_series_has_two_trading_days():
    assert shared.session.sessions_between(date(2026, 10, 9), date(2026, 10, 13), set()) == 2          # Mon 12th, Tue 13th
    assert shared.session.sessions_between(date(2026, 10, 9), date(2026, 10, 13), {"2026-10-12"}) == 1
    assert shared.session.sessions_between(date(2026, 10, 13), date(2026, 10, 13), set()) == 0
    assert shared.session.sessions_between(date(2026, 10, 6), date(2026, 10, 13), set()) == 5


def test_the_guide_uses_the_exchange_calendar_for_days_to_expiry_and_flags_the_eve():
    g = guide(cfg=cfg(holidays={"2026-10-08"}))
    assert row(g, "ATM")["dte_trading"] == 4 and row(g, "ATM")["dte_calendar"] == 7
    eve = og.build_guide(chain_fixture(), symbol="NIFTY", direction="BUY", entry=22550.0, stop=22450.0,
                         now=datetime(2026, 10, 12, 10, 0, tzinfo=og.IST), cfg=cfg())
    assert "EXPIRY_EVE" in row(eve, "ATM")["flags"]
    day = og.build_guide(chain_fixture(), symbol="NIFTY", direction="BUY", entry=22550.0, stop=22450.0,
                         now=datetime(2026, 10, 13, 10, 0, tzinfo=og.IST), cfg=cfg())
    assert "EXPIRY_DAY" in row(day, "ATM")["flags"]


# ── events and IV percentile (T-320) ─────────────────────────────────────────
def test_the_shipped_event_calendar_is_valid_and_primary_sourced():
    # T-483 (9 Oct 2026): it no longer ships empty; T-2684: RBI, MoSPI and FOMC dates, each from its official page
    events = option_facts.load_events()
    text = (option_facts.CONFIG_DIR / "event_calendar.yaml").read_text(encoding="utf-8")
    assert "schema_version: 1" in text and events
    rbi = [e for e in events if e["kind"] == "RBI_POLICY"]
    assert rbi and all(e["source"].startswith("https://www.rbi.org.in/") for e in rbi)
    assert all(e["source"].startswith("https://") and e["retrieved"] for e in events)


def test_load_events_skips_malformed_entries_and_never_invents(tmp_path):
    p = tmp_path / "e.yaml"
    p.write_text("events:\n- {date: '2026-10-08', kind: RBI_POLICY, label: x, source: s}\n- {kind: BUDGET}\n- junk\n"
                 "- {date: not-a-date}\n", encoding="utf-8")
    events = option_facts.load_events(p)
    assert len(events) == 1 and events[0]["date"] == date(2026, 10, 8) and events[0]["symbols"] == []


def test_event_in_window_flag_depends_on_the_holding_window_and_symbol():
    events = [{"date": date(2026, 10, 8), "kind": "RBI_POLICY", "label": "RBI", "symbols": [], "source": "s"},
              {"date": date(2026, 10, 8), "kind": "RESULTS", "label": "X results", "symbols": ["RELIANCE"], "source": "s"}]
    intraday = guide(cfg=cfg(events=events))
    assert intraday["events_in_window"] == [] and "EVENT_IN_WINDOW" not in row(intraday, "ATM")["flags"]
    multi = guide(cfg=cfg(events=events), hold_trading_days=2)                 # window 6 Oct .. 8 Oct
    assert [e["kind"] for e in multi["events_in_window"]] == ["RBI_POLICY"]   # the RELIANCE result is not NIFTY's
    assert "EVENT_IN_WINDOW" in row(multi, "ATM")["flags"]


def test_iv_percentile_is_null_without_enough_history_then_ranks():
    assert og.iv_percentile([12.0] * 5, 13.0, 20) == {"value": None, "history_days": 5, "reason": "NEEDS_20_SESSIONS_HAVE_5"}
    assert og.iv_percentile([], None, 20)["reason"] == "NO_CURRENT_IV"
    hist = [10.0 + 0.1 * i for i in range(25)]                                  # 10.0 .. 12.4
    assert og.iv_percentile(hist, 12.0, 20)["value"] == 84.0                    # 21 of 25 values are <= 12.0
    g = guide(iv_history=hist)
    assert g["iv_percentile"]["value"] == 100.0 and "IV_PERCENTILE_HIGH" in row(g, "ATM")["flags"]    # ATM IV 14.0 above all
    assert guide()["iv_percentile"]["value"] is None


def test_t2982_iv_history_comes_from_market_data_over_http_not_a_file():
    """Old code: the guide opened market-data's snapshots.db itself (not mounted in the ideas container), so live
    iv_percentile.history_days was always 0. Now it asks market-data's GET /api/snapshots/atm-iv-history."""
    asked = []

    def handler(request):
        if request.url.path == "/api/snapshots/atm-iv-history":
            asked.append(dict(request.url.params))
            days = [{"day": f"2026-09-{1 + i:02d}", "atm_iv": 10.0 + 0.1 * i} for i in range(25)] + [{"day": "x", "atm_iv": 900.0}]
            return httpx.Response(200, json={"symbol": "NIFTY", "before": "2026-10-06", "days": days})
        return httpx.Response(200, json=chain_fixture())

    body = _client(handler).get("/api/ideas/option-guide", params={"side": "BUY", "stop": 22450}).json()
    assert asked == [{"symbol": "NIFTY", "before": "2026-10-06"}]          # the IST session day of the clock
    assert body["iv_percentile"]["history_days"] == 25                     # the implausible 900 % is left out
    assert body["iv_percentile"]["value"] == 100.0 and body["iv_percentile"]["reason"] is None

    def history_down(request):
        if request.url.path == "/api/snapshots/atm-iv-history":
            return httpx.Response(503, json={"detail": "down"})
        return httpx.Response(200, json=chain_fixture())

    body = _client(history_down).get("/api/ideas/option-guide", params={"side": "BUY", "stop": 22450}).json()
    rank = body["iv_percentile"]
    assert body["available"] and (rank["value"], rank["history_days"], rank["reason"]) == (None, 0, "NEEDS_20_SESSIONS_HAVE_0")


def test_t2982_the_option_guide_opens_no_sqlite_file():
    for name in ("option_guide.py", "option_guide_router.py"):
        text = (Path(og.__file__).parent / name).read_text(encoding="utf-8")
        assert "sqlite3" not in text and "snapshots.db" not in text and "INSIGHT_DATA_CACHE" not in text, name


# ── debit spread only for multi-day horizons ─────────────────────────────────
def test_debit_spread_alternative_only_when_the_horizon_is_multi_day():
    assert guide()["alternatives"] == []
    alt = guide(hold_trading_days=3)["alternatives"][0]
    assert alt["type"] == "DEBIT_SPREAD" and alt["legs"] == ["+22550 CE", "-22650 CE"] and alt["available"]
    assert alt["debit"] == 51.0                                                # buy ask 189.5, sell bid 138.5
    assert alt["max_loss_per_lot"] == round(51.0 * 65) and alt["max_profit_per_lot"] == round(49.0 * 65)
    assert alt["breakeven_underlying"] == 22601.0
    assert 0 < alt["net_delta"] < 0.53 and alt["risk_label"] == "MODELLED"
    put = guide("SELL", stop=22650.0, hold_trading_days=3)["alternatives"][0]
    assert put["available"] is True and put["legs"] == ["+22550 PE", "-22450 PE"] and put["debit"] == 36.0   # 161 - 125


# ── the endpoint ─────────────────────────────────────────────────────────────
def _client(handler, **kw):
    transport = httpx.MockTransport(handler)
    router = build_router("http://insight.test", client_factory=lambda timeout: httpx.AsyncClient(transport=transport), cfg=cfg(),
                          clock=lambda: NOW, **kw)
    app = FastAPI()
    app.include_router(router)
    return TestClient(app)


def test_endpoint_serves_the_guide_from_the_loopback_chain_with_the_requested_expiry():
    seen = []

    def handler(request):
        seen.append(str(request.url))
        return httpx.Response(200, json=chain_fixture())

    body = _client(handler).get("/api/ideas/option-guide",
                                params={"symbol": "nifty", "side": "BUY", "entry": 22550, "stop": 22450, "expiry": "2026-10-13"}).json()
    assert seen == ["http://insight.test/api/market/option-chain/NIFTY?expiry=2026-10-13",
                    "http://insight.test/api/snapshots/atm-iv-history?symbol=NIFTY&before=2026-10-06"]   # T-2982
    assert body["available"] and body["information_only"] and body["option_side"] == "CE" and len(body["rows"]) == 3
    atm = next(r for r in body["rows"] if r["position"] == "ATM")
    assert atm["break_even_premium"] is not None and atm["round_trip_cost_points_at_stop"] is not None


def test_endpoint_answers_unavailable_when_insight_is_down_and_validates_input():
    def down(request):
        raise httpx.ConnectError("refused")

    client = _client(down)
    body = client.get("/api/ideas/option-guide", params={"side": "BUY", "stop": 22450}).json()
    assert body["available"] is False and body["reason"] == "INSIGHT_UNREACHABLE_OR_NO_CHAIN" and body["information_only"]
    assert client.get("/api/ideas/option-guide", params={"side": "HOLD", "stop": 1}).status_code == 422
    assert client.get("/api/ideas/option-guide", params={"side": "BUY"}).status_code == 422
    assert client.get("/api/ideas/option-guide", params={"side": "BUY", "stop": 1, "symbol": "bad symbol!"}).status_code == 422


def test_t1566_a_stock_guide_asks_no_chain_and_says_so(monkeypatch):
    """Old code: every guide read for a stock sent a chain request answered 400 "Unknown symbol"."""
    import asyncio

    from ideas import chain_symbols
    monkeypatch.setenv("CHAIN_SYMBOLS_READ_ENABLED", "true")
    seen = []

    def handler(request):
        seen.append(str(request.url))
        if request.url.path == "/api/market/option-chain-symbols":
            return httpx.Response(200, json={"symbols": ["BANKNIFTY", "FINNIFTY", "MIDCPNIFTY", "NIFTY"]})
        if request.url.path != "/api/market/option-chain/NIFTY":
            return httpx.Response(400, json={"detail": "Unknown symbol RELIANCE", "status": "INVALID"})
        return httpx.Response(200, json=chain_fixture())

    asyncio.run(chain_symbols.refresh("http://insight.test",
                                      lambda timeout: httpx.AsyncClient(transport=httpx.MockTransport(handler))))
    client = _client(handler)
    for _ in range(10):
        body = client.get("/api/ideas/option-guide", params={"symbol": "RELIANCE", "side": "BUY", "stop": 1390}).json()
        assert body["available"] is False and body["reason"] == "CHAIN_NOT_SERVED" and "RELIANCE" in body["detail"]
    assert [u for u in seen if "/option-chain/" in u] == []
    ok = client.get("/api/ideas/option-guide", params={"side": "BUY", "entry": 22550, "stop": 22450}).json()
    assert ok["available"] and [u for u in seen if "/option-chain/" in u] == ["http://insight.test/api/market/option-chain/NIFTY"]


def test_the_guide_modules_never_touch_orders_credentials_or_kite():
    root = Path(og.__file__).parent
    for name in ("option_guide.py", "option_guide_router.py"):
        text = (root / name).read_text(encoding="utf-8")
        assert not re.search(r"place_order|modify_order|cancel_order|kiteconnect|access_token|api_secret", text), name
        assert "ideas.ideas.risk_gate" not in text and not re.search(r"^\s*(from|import)\s+src\b", text, re.M)


def test_debit_spread_is_unavailable_with_one_trading_day_left():
    chain = {**chain_fixture(), "expiry": "2026-10-07"}
    g = guide(chain=chain, hold_trading_days=3)
    assert g["rows"][0]["dte_trading"] == 1
    alt = g["alternatives"][0]
    assert alt["available"] is False and alt["reason"] == "DTE_TOO_LOW"


def test_lots_fit_is_a_strict_floor_with_no_epsilon():
    assert og._lots_fit(100.0, 299.9999999999) == 2
    assert og._lots_fit(100.0, 300.0) == 3
    assert og._lots_fit(0.30000000000000004 * 1000, 1.0) == 0
    assert og._lots_fit(None, 5.0) is None


def test_t3165_a_day_with_no_session_has_no_plan_exit():
    """Old: plan_exit_at 2026-11-07T15:15, a Saturday, and a countdown to it."""
    c = option_facts.load_config()
    saturday = option_facts.time_facts(expiry=date(2026, 11, 24), now=datetime(2026, 11, 7, 10, 0, tzinfo=og.IST), cfg=c, product="MIS", strike=25000, side="CE",
                                       spot=25000, iv_pct=12, lot=65, one_r=3000)
    assert saturday["plan_exit_at"] is None and saturday["minutes_to_plan_exit"] is None
    assert saturday["unavailable"]["plan_exit"] == "no session today"
    monday = option_facts.time_facts(expiry=date(2026, 11, 24), now=datetime(2026, 11, 9, 10, 0, tzinfo=og.IST), cfg=c, product="MIS", strike=25000, side="CE",
                                     spot=25000, iv_pct=12, lot=65, one_r=3000)
    assert monday["plan_exit_at"].startswith("2026-11-09T")

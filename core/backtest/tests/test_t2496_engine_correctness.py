"""T-2496: backtest engine correctness from the 31 Oct strategy research audit (docs/reviews/2026-10-31-strategy-
research.md section 6). Each test fails on the code before the fix. SIMULATED bars, the repository's config files,
no Kite, no cache, no clock.

1. MODELLED strike grid at NSE's strike interval (NIFTY 50, BANKNIFTY 100, ...), not 1 % of spot (E2).
2. Per-index expiry weekday history and the NSE holiday lists 2017-2025 through shared.session (E11).
3. Entry fills at the first available price at or after the order: a gap through the trigger fills at the bar's
   open; an order at a signal bar's close fills at the next bar's open (E6, E16).
4. Fees and index lot sizes by date (E8, E10).
5. INTRADAY history started on 1 Jan 2026 because pre-2026 days were UNVERIFIED (no holiday list): the signal's
   session open failed closed (E19).
6. Index bars carry no volume: the INTRADAY families are reported NOT_EVALUATED (NO_VOLUME_HISTORY), never 0 rows (E1).
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from types import SimpleNamespace

import pytest

import shared.session
import option_charges
from ideas.ideas.options import Contract
from ideas.ideas.series import IST, Bar
from backtest.core import engine, load_config
from backtest.outcomes import label_managed_exit, label_option_trade
from option_charges import load_costs

MODEL = engine.modelled_settings(load_config())
STOP, MARKET = "STOP", "MARKET"   # backtest.outcomes entry orders (literal, so the old code fails per test)
COSTS = __import__('option_charges').costs_on_base(load_costs(), None)   # T-3132: arithmetic on a fixed percent, not about the measured table


def at(y, m, d, hh, mm):
    return datetime(y, m, d, hh, mm, tzinfo=IST)


# ── 1. strike interval ────────────────────────────────────────────────────────────────────────────────────────

def test_index_strikes_use_the_nse_interval_not_one_percent_of_spot():
    # old rule: nice_step(1 % of 10,800) = 100 for NIFTY 2019, 500 for BANKNIFTY at 27,000
    assert engine.strike_step("NIFTY", date(2019, 6, 3), 10800, 10800, MODEL) == (50.0, "NSE_STRIKE_INTERVAL_UNVALIDATED")
    assert engine.strike_step("NIFTY", date(2026, 10, 5), 25000, 25000, MODEL) == (50.0, "NSE_STRIKE_INTERVAL")
    assert engine.strike_step("BANKNIFTY", date(2019, 6, 3), 27000, 27000, MODEL) == (100.0, "NSE_STRIKE_INTERVAL")
    assert engine.strike_step("FINNIFTY", date(2022, 10, 18), 18000, 18000, MODEL)[0] == 100.0
    assert engine.strike_step("FINNIFTY", date(2022, 10, 19), 18000, 18000, MODEL)[0] == 50.0
    assert engine.strike_step("MIDCPNIFTY", date(2023, 7, 26), 8000, 8000, MODEL)[0] == 25.0
    # a stock keeps the labelled percent-of-spot proxy
    assert engine.strike_step("RELIANCE", date(2019, 6, 3), 1300, 1300, MODEL) == (engine.nice_step(13.0),
                                                                                  engine.FALLBACK_STRIKE)


def test_modelled_nifty_chain_is_50_points_apart():
    contracts = engine.modelled_contracts("NIFTY", date(2019, 6, 3), 11900, 50.0, 65, MODEL)
    strikes = sorted({c.strike for c in contracts if c.option_type == "CE"})
    assert {b - a for a, b in zip(strikes, strikes[1:])} == {50.0}


# ── 2. expiry weekday history and holidays ────────────────────────────────────────────────────────────────────

def test_banknifty_weeklies_move_to_wednesday_from_september_2023():
    out = engine.modelled_expiries("BANKNIFTY", date(2023, 8, 28), MODEL)
    assert date(2023, 8, 31) in out                          # last Thursday weekly/monthly before the change
    assert date(2023, 9, 6) in out and date(2023, 9, 7) not in out   # first Wednesday weekly (NSE/FAOP/57540)
    assert date(2023, 9, 28) in out and date(2023, 9, 27) not in out  # monthly stays Thursday; no weekly that week


def test_banknifty_and_midcap_monthlies_follow_their_own_history():
    assert date(2024, 3, 27) in engine.modelled_expiries("BANKNIFTY", date(2024, 3, 1), MODEL)    # Wednesday monthly
    assert date(2025, 1, 30) in engine.modelled_expiries("BANKNIFTY", date(2025, 1, 2), MODEL)    # back to Thursday
    mid = engine.modelled_expiries("MIDCPNIFTY", date(2023, 8, 17), MODEL)
    assert date(2023, 8, 21) in mid and date(2023, 8, 23) not in mid      # Monday from 17 Aug 2023 (NSE/FAOP/57538)
    assert date(2023, 8, 28) in mid and date(2023, 8, 30) not in mid      # Aug 2023 monthly preponed to Monday
    # NIFTY and stocks keep the one default rule
    assert engine.modelled_expiries("NIFTY", date(2023, 9, 4), MODEL)[0] == date(2023, 9, 7)


def test_pre_2026_holidays_come_from_the_nse_lists_through_market_schedule():
    sched = shared.session.load()
    assert sched.is_trading_day(date(2023, 3, 30)) is False        # Ram Navami 2023 (NSE/CMTR/54757)
    assert sched.is_trading_day(date(2019, 6, 3)) is True          # was None (UNKNOWN) before T-2496
    assert sched.is_trading_day(date(2016, 11, 1)) is None         # 2016: no verified list
    # Thursday 30 Mar 2023 holiday: the NIFTY weekly moves to Wednesday 29 Mar
    out = engine.modelled_expiries("NIFTY", date(2023, 3, 27), MODEL)
    assert date(2023, 3, 29) in out and date(2023, 3, 30) not in out


def test_session_days_for_the_client_stay_the_newest_two_years():
    years = {d[:4] for d in shared.session.load().session_days()["days"]}
    assert len(years) == shared.session.SESSION_DAYS_YEARS and "2026" in years


# ── 3. fills ──────────────────────────────────────────────────────────────────────────────────────────────────

FIVE = 5


def bar(hh, mm, o, h, low, c):
    return Bar(at(2026, 10, 6, hh, mm), o, h, low, c, 100)


def test_a_stop_entry_that_gaps_through_the_trigger_fills_at_the_open():
    # buy-stop 100, the 09:30 bar opens 106 (gap), activation at its close 09:35; stop 80, T1 140
    bars = [bar(9, 30, 106, 110, 104, 108), bar(9, 35, 108, 112, 101, 103)]
    out = label_option_trade(100.0, 80.0, [140.0], 65, bars, at(2026, 10, 6, 9, 35), COSTS,
                             {"bar_interval_minutes": FIVE, "entry_order": STOP})
    assert out["entry"] == 106 and out["fill_basis"] == "GAP_OPEN" and out["planned_entry"] == 100.0
    assert out["r_multiple"] == round((103 - 106) / 26, 3)       # risk from the fill
    # without a gap the trigger price stands
    calm = [bar(9, 30, 97, 103, 96, 102), bar(9, 35, 102, 104, 101, 103)]
    out = label_option_trade(100.0, 80.0, [140.0], 65, calm, at(2026, 10, 6, 9, 35), COSTS,
                             {"bar_interval_minutes": FIVE, "entry_order": STOP})
    assert out["entry"] == 100.0 and out["fill_basis"] == "TRIGGER"


def test_the_activation_bar_is_labelled_after_the_fill():
    # T1 140 traded inside the activation bar after the trigger: the old window skipped this bar
    bars = [bar(9, 30, 97, 141, 96, 139), bar(9, 35, 139, 139, 120, 121)]
    out = label_option_trade(100.0, 80.0, [140.0], 65, bars, at(2026, 10, 6, 9, 35), COSTS,
                             {"bar_interval_minutes": FIVE, "entry_order": STOP})
    assert out["outcome"] == "T1_BEFORE_STOP" and out["first_touch_at"] == at(2026, 10, 6, 9, 30).isoformat()
    # a stop touch in the activation bar of a non-gapped fill counts, conservatively and marked ambiguous
    bars = [bar(9, 30, 85, 101, 79, 100), bar(9, 35, 100, 105, 99, 104)]
    out = label_option_trade(100.0, 80.0, [140.0], 65, bars, at(2026, 10, 6, 9, 35), COSTS,
                             {"bar_interval_minutes": FIVE, "entry_order": STOP})
    assert out["outcome"] == "STOP_FIRST" and out["ambiguous"] is True and out["exit_price"] == 80.0


def test_a_market_entry_at_a_signal_close_fills_at_the_next_bar_open():
    bars = [bar(9, 35, 103, 106, 102, 105), bar(9, 40, 105, 107, 104, 106)]
    out = label_option_trade(100.0, 80.0, [140.0], 65, bars, at(2026, 10, 6, 9, 35), COSTS,
                             {"bar_interval_minutes": FIVE, "entry_order": MARKET})
    assert out["entry"] == 103 and out["fill_basis"] == "NEXT_BAR_OPEN" and out["exit_price"] == 106
    # no bar left on the signal's day: no fill (never the next morning)
    late = [Bar(at(2026, 10, 7, 9, 15), 90, 95, 89, 94, 100)]
    out = label_option_trade(100.0, 80.0, [140.0], 65, late, at(2026, 10, 6, 15, 30), COSTS,
                             {"bar_interval_minutes": FIVE, "entry_order": MARKET})
    assert out["outcome"] == "NO_DATA" and out["entry"] == 100.0


def test_a_stop_that_gaps_fills_at_the_open_and_the_managed_exit_uses_the_fill():
    bars = [bar(9, 30, 106, 110, 104, 108), bar(9, 35, 75, 78, 70, 72)]
    out = label_option_trade(100.0, 80.0, [140.0], 65, bars, at(2026, 10, 6, 9, 35), COSTS,
                             {"bar_interval_minutes": FIVE, "entry_order": STOP})
    assert out["exit_price"] == 75 and out["gross_rupees"] == round((75 - 106) * 65, 2)
    managed = label_managed_exit(100.0, 80.0, [140.0], 65, bars, at(2026, 10, 6, 9, 35), COSTS,
                                 {"bar_interval_minutes": FIVE, "entry_order": STOP}, at(2026, 10, 6, 15, 15),
                                 {"runner_t1_multiple": 2.0, "partial_at_t1": 0.5})
    assert managed["gross_rupees"] == round((75 - 106) * 65, 2)


def test_trade_rows_carry_the_fill_and_the_plan():
    contract = Contract("NIFTY26OCT25000CE~MODEL", 1, "NIFTY", date(2026, 10, 13), 25000, "CE", 65)
    bars = [bar(9, 30, 106, 110, 104, 108), bar(9, 35, 108, 112, 101, 103)]
    row = engine._trade("MODELLED", "5minute", "NIFTY", "STAGED_BREAKOUT", "CE", date(2026, 10, 6),
                        at(2026, 10, 6, 9, 35), 100.0, 80.0, [140.0], contract, bars, FIVE, COSTS, {}, 1, {},
                        entry_order=STOP, lot_basis="DATED_LOT")
    assert (row["entry"], row["planned_entry"], row["fill_basis"]) == (106, 100.0, "GAP_OPEN")
    assert row["risk_rupees"] == round(26 * 65, 2) and row["lot_size_basis"] == "DATED_LOT"
    assert engine.staged_order(SimpleNamespace(detail={"condition": "at"})) == MARKET
    assert engine.staged_order(SimpleNamespace(detail={"condition": "above"})) == STOP


# ── 4. dated fees and lot sizes ───────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("day,schedule,stt,txn", [
    (date(2019, 6, 3), "fees-2016-06-01", 0.05, 0.05),
    (date(2021, 2, 1), "fees-2021-01-01", 0.05, 0.053),
    (date(2023, 6, 1), "fees-2023-04-01", 0.0625, 0.05),
    (date(2024, 12, 2), "fees-2024-10-01", 0.10, 0.03503),
])
def test_pre_2026_trades_are_priced_with_the_schedule_of_their_date(day, schedule, stt, txn):
    dated, label = option_charges.schedule_for(COSTS, day)
    assert label == {"id": schedule, "basis": "DATED"}
    assert dated["stt"]["sell_side_pct_of_premium"] == stt and dated["exchange"]["nse_txn_pct_of_premium"] == txn


def test_sebi_fee_halved_june_2020_to_march_2021_and_no_schedule_before_june_2016():
    assert option_charges.schedule_for(COSTS, date(2020, 9, 1))[0]["sebi"]["turnover_fee_rupees_per_crore"] == 5
    assert option_charges.schedule_for(COSTS, date(2021, 4, 1))[0]["sebi"]["turnover_fee_rupees_per_crore"] == 10
    assert option_charges.schedule_for(COSTS, date(2016, 5, 2))[1]["basis"] == option_charges.SCENARIO_CURRENT


@pytest.mark.parametrize("underlying,expiry,lot,basis", [
    ("NIFTY", date(2021, 7, 22), 75, "DATED_LOT_UNVALIDATED"),
    ("NIFTY", date(2021, 7, 29), 50, "DATED_LOT"),
    ("NIFTY", date(2024, 5, 30), 25, "DATED_LOT"),
    ("NIFTY", date(2026, 1, 6), 65, "DATED_LOT"),
    ("BANKNIFTY", date(2025, 8, 28), 35, "DATED_LOT"),
    # T-1192, NSE/FAOP/64625 annexure (old rows: 75 from 27 Dec 2024, 30 / 65 / 120 from Dec 2024, all inferred)
    ("NIFTY", date(2024, 12, 26), 25, "DATED_LOT"),         # Dec 2024 monthly: existing lot
    ("NIFTY", date(2025, 1, 2), 75, "DATED_LOT"),           # first weekly with the revised lot
    ("NIFTY", date(2025, 1, 30), 25, "DATED_LOT"),          # Jan 2025 monthly, created before 20 Nov 2024: still 25
    ("NIFTY", date(2025, 2, 27), 75, "DATED_LOT"),          # first revised monthly
    ("BANKNIFTY", date(2025, 1, 29), 15, "DATED_LOT"),      # last monthly with the existing lot
    ("BANKNIFTY", date(2025, 2, 26), 30, "DATED_LOT"),
    ("FINNIFTY", date(2025, 1, 28), 25, "DATED_LOT"),
    ("FINNIFTY", date(2025, 2, 25), 65, "DATED_LOT"),
    ("MIDCPNIFTY", date(2025, 1, 27), 50, "DATED_LOT"),
    ("MIDCPNIFTY", date(2025, 2, 24), 120, "DATED_LOT"),
    # NSE/FAOP/67372 (28 Mar 2025): BANKNIFTY 30 -> 35, MIDCPNIFTY 120 -> 140; Apr-Jun 2025 monthlies keep the old lot
    ("BANKNIFTY", date(2025, 6, 26), 30, "DATED_LOT"), ("BANKNIFTY", date(2025, 7, 31), 35, "DATED_LOT"),
    ("MIDCPNIFTY", date(2025, 6, 26), 120, "DATED_LOT"), ("MIDCPNIFTY", date(2025, 7, 31), 140, "DATED_LOT"),
    ("NIFTY", date(2025, 6, 26), 75, "DATED_LOT"), ("FINNIFTY", date(2025, 6, 24), 65, "DATED_LOT"),   # "unchanged"
    # NSE/FAOP/70616 (3 Oct 2025) annexure: last expiries with the existing lot 23-Dec-2025 (NIFTY weekly) and
    # 30-Dec-2025 (monthlies); first with the revised lot 06-Jan-2026 (NIFTY weekly) and 27-Jan-2026 (monthlies)
    ("NIFTY", date(2025, 12, 23), 75, "DATED_LOT"), ("NIFTY", date(2025, 12, 30), 75, "DATED_LOT"),
    ("NIFTY", date(2026, 1, 6), 65, "DATED_LOT"), ("NIFTY", date(2026, 1, 27), 65, "DATED_LOT"),
    ("BANKNIFTY", date(2025, 12, 30), 35, "DATED_LOT"), ("BANKNIFTY", date(2026, 1, 27), 30, "DATED_LOT"),
    ("FINNIFTY", date(2025, 12, 30), 65, "DATED_LOT"), ("FINNIFTY", date(2026, 1, 27), 60, "DATED_LOT"),
    ("MIDCPNIFTY", date(2025, 12, 30), 140, "DATED_LOT"), ("MIDCPNIFTY", date(2026, 1, 27), 120, "DATED_LOT"),
    # NSE/FAOP/32134 (31 Mar 2016) and NSE/FAOP/39012 (28 Sep 2018): BANKNIFTY 30 -> 40 from the Jul 2016 expiry,
    # 40 -> 20 from 26 Oct 2018 (old rows: 25 for every expiry before Jul 2023)
    ("BANKNIFTY", date(2016, 6, 30), 30, "DATED_LOT_UNVALIDATED"), ("BANKNIFTY", date(2016, 7, 28), 40, "DATED_LOT"),
    ("BANKNIFTY", date(2018, 10, 25), 40, "DATED_LOT"), ("BANKNIFTY", date(2018, 11, 1), 20, "DATED_LOT"),
    ("BANKNIFTY", date(2021, 6, 24), 25, "DATED_LOT_UNVALIDATED"),
    # the live NIFTY chain (Kite instrument list, 1 Nov 2026) serves 65 for the 3 Nov 2026 expiry: the history agrees
    ("NIFTY", date(2026, 11, 3), 65, "DATED_LOT"),
    ("RELIANCE", date(2019, 6, 27), 500, "CURRENT_CATALOGUE"),
])
def test_index_lots_follow_the_contract_expiry(underlying, expiry, lot, basis):
    assert engine.dated_lot(underlying, expiry, MODEL, 500) == (lot, basis)


def test_modelled_contracts_carry_the_lot_of_their_expiry():
    contracts = engine.modelled_contracts("NIFTY", date(2024, 4, 22), 22300, 50.0, 65, MODEL)
    lots = {c.expiry: c.lot_size for c in contracts}
    assert lots[date(2024, 4, 25)] == 50 and lots[date(2024, 5, 2)] == 25


# ── staged times in backtest: shared.session anchors resolved per session (T-2500 reader) ─────────────────────

def test_scoreboard_resolves_the_anchored_idea_expiry_per_session():
    """ideas.yaml staged.idea_expiry is an anchor ('CM_CAS.close-15m'); the scoreboard passed it to
    time.fromisoformat (ValueError). Resolved by params.staged_time for the session: 15:00 on a 15:15-close day."""
    from backtest.tools import scoreboard
    from ideas.ideas.params import load_params
    day = "2026-10-22"
    reference = {"staged_alerts": [{"id": "r1", "session": day, "symbol": "NIFTY 50", "stage": "IDEA", "time": "10:00",
                                    "contract": {"underlying": "NIFTY", "expiry": "2026-10-27", "strike": 25000,
                                                 "option_type": "CE"},
                                    "published": {"entry": 100, "stop": 80, "targets": [120]}}]}
    catalogue = [{"name": "NIFTY", "expiry": "2026-10-27", "strike": 25000, "option_type": "CE",
                  "tradingsymbol": "NIFTY26OCT25000CE", "lot_size": 65}]
    late = Bar(at(2026, 10, 22, 15, 5), 99, 101, 98, 100, 10)            # trades the entry only after 15:00

    class Bars:
        def get(self, symbol):
            return [late], [late], "1minute"

    staged = load_params()["staged"]
    assert staged["idea_expiry"] == "CM_CAS.close-15m"
    out = scoreboard.reference_trades(reference, {day}, catalogue, Bars(), staged)
    assert out[0]["entered"] is False and out[0]["activation_source"] == "never traded at entry 10:00–15:00"


def test_target_exit_study_risk_cutoff_moves_with_the_session_close():
    """The E1 cut-off was a literal "14:45" (30 minutes before the 15:15 close it was designed on); it is that anchor."""
    from backtest.tools import target_exit_study as tes
    from datetime import time
    assert tes.cutoff_at(tes.CUTOFF_RISK, date(2026, 10, 16)) == time(14, 45)
    assert tes.cutoff_at(tes.CUTOFF_RISK, date(2026, 12, 8)) == time(15, 0)     # 15:30 close from 7 Dec 2026
    assert tes.after_cutoff(tes.CUTOFF_RISK, at(2026, 12, 8, 14, 50)) is False


# ── 5 / 6. INTRADAY coverage: unverified calendar and no volume history ───────────────────────────────────────

def _bars(day, volume):
    t0 = datetime(day.year, day.month, day.day, 9, 15, tzinfo=IST)
    return [Bar(t0 + timedelta(minutes=5 * i), 100, 101, 99, 100, volume) for i in range(3)]


def test_intraday_untestable_reasons():
    assert engine.intraday_untestable(_bars(date(2019, 6, 3), 0), date(2019, 6, 3)) == engine.NO_VOLUME_HISTORY
    assert engine.intraday_untestable(_bars(date(2016, 11, 1), 10), date(2016, 11, 1)) == engine.UNVERIFIED_CALENDAR
    assert engine.intraday_untestable(_bars(date(2019, 6, 3), 10), date(2019, 6, 3)) is None


def test_index_intraday_cells_are_reported_not_testable_instead_of_zero_rows(monkeypatch):
    session = date(2026, 10, 5)
    bars = _bars(session, 0)                                       # Kite index candles: volume 0
    daily = [Bar(datetime(2026, 9, 1, 9, 15, tzinfo=IST) + timedelta(days=k), 24900, 25000, 24800, 24950, 0)
             for k in range(31)]   # to 1 Oct, the previous session of 5 Oct (2 Oct a holiday; T-2797)

    class Cache:
        def bars(self, interval, symbol):
            return bars if interval == "5minute" else []

        def daily(self, symbol):
            return daily

        def contracts(self):
            return {"NIFTY": [Contract("NIFTY26OCT25000CE", 7, "NIFTY", date(2026, 10, 27), 25000, "CE", 65)]}

    monkeypatch.setattr(engine, "daily_contexts", lambda symbol, rows: [SimpleNamespace(session=daily[-1].session,
                                                                                         atr=100)])
    monkeypatch.setattr(engine, "realised_vol", lambda rows, model: 0.25)
    ctx = SimpleNamespace(cache=Cache(), model=MODEL, config={}, families=set(engine.INTRADAY.values()), horizon=1,
                          costs={}, labelling={}, lots=1, rate=0.065, params={}, staged={})
    sink: list = []
    assert engine.modelled_trades(ctx, "NIFTY", "5minute", lambda _: None, not_evaluated=sink) == []
    assert sink == [("MODELLED", "NIFTY", "2026-10-05", engine.NO_VOLUME_HISTORY)]
    assert "futures" in engine.NOT_EVALUATED_REASONS[engine.NO_VOLUME_HISTORY]

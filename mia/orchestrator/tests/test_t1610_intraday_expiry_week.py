"""T-1610 (24 Oct 2026): the intraday option family (opening-range break, simulate_options) picks its contract by NSE
trading sessions to expiry, with the staged cards' one floor helper, and in the expiry week exits the same day at the
F&O close instead of being closed at once.

Live 21-23 Oct 2026: ``options.min_days_to_expiry`` 7 CALENDAR days gave all 55 cards of this family the November
contract (52 of 54 quoted THIN) while the October contract at the same strike traded about 23x the volume
(docs/reviews/2026-10/t1592-expiry-week-contract.md sections 3, 8 and 9). ``options.exit_days_before_expiry`` 7 would
have closed an October idea at its first bar (at the latest bar of a live pass). Expiries: the Kite NFO list of 21 Oct
2026, 27 Oct (the last Tuesday) and 23 Nov; 20 Oct is an NSE holiday."""
from __future__ import annotations

from datetime import date, datetime, time, timedelta
from pathlib import Path

import pytest
import yaml

from orchestrator.ideas import options, simulate, staged
from orchestrator.ideas.equity import DailyContext
from orchestrator.ideas.options import (EXPIRY_WEEK_SESSIONS, Contract, IntradaySignal, OptionLevels, choose_contract,
                                        same_day_exit_due)
from orchestrator.ideas.params import load_params
from orchestrator.ideas.series import IST, Bar

OCT, NOV = date(2026, 10, 27), date(2026, 11, 23)
FRI_16, MON_19, WED_21, THU_22, FRI_23 = (date(2026, 10, 16), date(2026, 10, 19), date(2026, 10, 21),
                                          date(2026, 10, 22), date(2026, 10, 23))
CONFIG = Path(__file__).resolve().parents[2] / "config"
PARAMS = load_params()
# T-2348: the default plan is flat by the plan exit (15:15), before the F&O close; the expiry-week rule below is the rule
# of a CARRIED plan (the trader's own choice), so these engine tests run with carry chosen
CARRY = {**PARAMS, "plan_exit": {**PARAMS["plan_exit"], "flat_by_close": False}}


def chain(expiries=(OCT, NOV)) -> list[Contract]:
    """HINDZINC both months, strikes 490-530, lot 1225 (as test_t1592_expiry_week_contract)."""
    out, token = [], 100
    for expiry in expiries:
        tag = expiry.strftime("%b").upper()
        for strike in range(490, 531, 10):
            for side in ("CE", "PE"):
                token += 1
                out.append(Contract(f"HINDZINC26{tag}{strike}{side}", token, "HINDZINC", expiry, float(strike), side,
                                    1225))
    return out


# ---- the pick ------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("day, expiry", [(FRI_16, OCT), (MON_19, OCT), (WED_21, OCT), (THU_22, OCT), (FRI_23, NOV)])
def test_intraday_pick_keeps_the_current_month_on_e4_and_e3(day, expiry):
    # old rule (7 calendar days): November from Wed 21 Oct (6 days), i.e. for all three carded days
    pick = choose_contract(chain(), 509.5, "PE", day, PARAMS)
    assert pick.expiry == expiry and pick.strike == 500.0


def test_one_floor_helper_for_both_families():
    assert PARAMS["options"]["min_sessions_to_expiry"] == 3
    assert "min_days_to_expiry" not in PARAMS["options"] and "exit_days_before_expiry" not in PARAMS["options"]
    assert staged.session_eligible is options.session_eligible   # staged imports the one helper, no copy
    for day in (MON_19, WED_21, THU_22, FRI_23):
        eligible, _ = staged.expiry_eligible(chain(), "PE", day, PARAMS["staged"], False)
        assert min(c.expiry for c in eligible) == choose_contract(chain(), 509.5, "PE", day, PARAMS).expiry
    with pytest.raises(KeyError):   # a missing key fails, no code default
        choose_contract(chain(), 509.5, "PE", WED_21, {"options": {}})


def test_same_day_exit_window_is_the_expiry_week():
    assert EXPIRY_WEEK_SESSIONS == 4   # NSE Clearing 009/2020: delivery margin from E-4
    assert [same_day_exit_due(d, OCT) for d in (FRI_16, MON_19, WED_21, THU_22)] == [False, False, True, True]
    assert not same_day_exit_due(FRI_23, NOV)


# ---- the exit (simulate_options, shared by the live option lane, replay and the backtest) ---------------------------

def ctx(session: date) -> DailyContext:
    return DailyContext(symbol="HINDZINC", session=session, open=522, high=530, low=520.6, close=521, volume=1000,
                        ema9=525, ema20=526, ema50=520, ema200=480, rsi=40, atr=16.3, macd_hist=-1, volume_ratio=1.0,
                        avg_volume20=1000, turnover_cr=50, hh20=540, hh50=560, hh252=600, ll20=500, ll50=480, low3=515,
                        high3=535, ret20=-0.02, sessions=300)


def five(day: date, start: time = time(9, 15), end: time = time(15, 40), price: float = 10.0) -> list[Bar]:
    at, out = datetime.combine(day, start, IST), []
    while at + timedelta(minutes=5) <= datetime.combine(day, end, IST):
        out.append(Bar(at, price, price + 0.2, price - 0.2, price, 100))
        at += timedelta(minutes=5)
    return out


@pytest.fixture
def engine(monkeypatch):
    """The real simulate_options with the signal, the volume profile and the premium levels fixed: a PE signal on the
    session in ``signal_days`` confirmed at 10:00, entry Rs 10, stop Rs 8, targets 12 / 13 / 14.65."""
    signal_days: set[date] = set()

    def signal(prev, bars, params, profile=None):
        day = bars[0].session
        if day not in signal_days:
            return None
        bar = next(b for b in bars if b.ts.astimezone(IST).time() == time(9, 55))
        return IntradaySignal("HINDZINC", "PE", bar, 509.5, 520.6, 525, 512, 530, 520.6, 515, 3.5, ("broke below",))

    monkeypatch.setattr(simulate, "find_intraday_signal", signal)
    monkeypatch.setattr(simulate, "profiles_for", lambda _bars, days, *a, **k: {d: object() for d in days})
    monkeypatch.setattr(simulate, "premium_levels",
                        lambda *a, **k: OptionLevels(10.0, 8.0, (12.0, 13.0, 14.65), 0.4, -0.4, 46.5))

    def run(days, signal_on, contracts, option_bars, params=CARRY):
        signal_days.clear()
        signal_days.add(signal_on)
        underlying = [b for d in days for b in five(d, end=time(15, 30), price=509.0)]
        contexts = [ctx(d - timedelta(days=1)) for d in days] + [ctx(FRI_16 - timedelta(days=3))]
        return simulate.simulate_options("HINDZINC", [], underlying, days, contracts, option_bars, params,
                                         contexts=sorted(contexts, key=lambda c: c.session))
    return run


def oct_pe() -> Contract:
    return next(c for c in chain() if c.tradingsymbol == "HINDZINC26OCT500PE")


def test_an_e4_idea_is_not_closed_at_its_next_bar_in_a_live_pass(engine):
    # live at 11:00 on E-4: bars to 10:55. Old rule: EXPIRY_EXIT on the 10:55 bar, minutes after the entry
    (idea,) = engine([WED_21], WED_21, chain(), {oct_pe().instrument_token: five(WED_21, end=time(11, 0))})
    assert idea.contract["tradingsymbol"] == "HINDZINC26OCT500PE"
    assert idea.status == "ACTIVE" and not any(e.type == "EXPIRY_EXIT" for e in idea.events)
    assert any(r.startswith("Expiry week: 4 trading sessions") and "Exit the same day" in r for r in idea.reasons)


def test_an_e4_idea_exits_at_the_fo_close_the_same_day(engine):
    (idea,) = engine([WED_21], WED_21, chain(), {oct_pe().instrument_token: five(WED_21)})
    last = idea.events[-1]
    assert idea.status == "CLOSED" and last.type == "EXPIRY_EXIT"
    assert last.at == datetime(2026, 10, 21, 15, 40, tzinfo=IST)   # FO.close, session_schedule.yaml (CAS era)


def test_the_default_plan_exits_at_the_plan_exit_before_the_fo_close(engine):
    # T-2348: flat by 15:15 (INDEX.close) on any day, the expiry week included; never carried to a later session
    (idea,) = engine([WED_21], WED_21, chain(), {oct_pe().instrument_token: five(WED_21)}, params=PARAMS)
    assert idea.events[-1].type == "TIME_EXIT" and idea.events[-1].detail["reason"] == "PLAN_EXIT"
    assert idea.events[-1].at == datetime(2026, 10, 21, 15, 15, tzinfo=IST)
    nov_pe = next(c for c in chain() if c.tradingsymbol == "HINDZINC26NOV500PE")
    (nov,) = engine([FRI_23], FRI_23, chain(), {nov_pe.instrument_token: five(FRI_23)}, params=PARAMS)
    assert nov.status == "CLOSED" and nov.events[-1].detail["reason"] == "PLAN_EXIT"


def test_an_e6_idea_is_carried_and_exits_at_the_first_expiry_week_close(engine):
    # carried 16 Oct (E-6) and 19 Oct (E-5); 21 Oct (E-4, after the 20 Oct holiday) closes it at the F&O close. The old
    # rule exited on 21 Oct too but at the latest bar, which in a live pass is the first bar of the morning
    bars = five(FRI_16) + five(MON_19) + five(WED_21)
    (idea,) = engine([FRI_16, MON_19, WED_21], FRI_16, chain(), {oct_pe().instrument_token: bars})
    assert not any("Expiry week" in r for r in idea.reasons)   # E-6 entry: no expiry-week line
    assert idea.events[-1].type == "EXPIRY_EXIT" and idea.events[-1].at == datetime(2026, 10, 21, 15, 40, tzinfo=IST)
    (live,) = engine([FRI_16, MON_19, WED_21], FRI_16, chain(),
                     {oct_pe().instrument_token: five(FRI_16) + five(MON_19) + five(WED_21, end=time(9, 30))})
    assert live.status == "ACTIVE"   # 09:30 on E-4: not closed at the morning's first bars


def test_a_thin_contract_without_a_close_bar_exits_once_its_session_is_over(engine):
    # no trade after 14:00 on E-4: unknown while 21 Oct is the last session; closed at the 13:55 bar once 22 Oct runs
    bars = five(WED_21, end=time(14, 0)) + five(THU_22)
    (idea,) = engine([WED_21], WED_21, chain(), {oct_pe().instrument_token: bars})
    assert idea.status == "ACTIVE"
    (idea,) = engine([WED_21, THU_22], WED_21, chain(), {oct_pe().instrument_token: bars})
    assert idea.events[-1].type == "EXPIRY_EXIT" and idea.events[-1].at == datetime(2026, 10, 21, 14, 0, tzinfo=IST)


def test_a_next_month_idea_is_carried(engine):
    nov_pe = next(c for c in chain() if c.tradingsymbol == "HINDZINC26NOV500PE")
    (idea,) = engine([FRI_23], FRI_23, chain(), {nov_pe.instrument_token: five(FRI_23)})
    assert idea.contract["tradingsymbol"] == "HINDZINC26NOV500PE" and idea.status == "ACTIVE"
    assert not any("Expiry week" in r for r in idea.reasons)


# ---- settings -------------------------------------------------------------------------------------------------------

def test_registry_row_is_uncalibrated_with_evidence():
    rows = {r["id"]: r for r in yaml.safe_load((CONFIG / "settings_registry.yaml").read_text(encoding="utf-8"))["settings"]}
    row = rows["rules.intraday_option_min_sessions_to_expiry"]
    assert row["source"]["path"] == "options.min_sessions_to_expiry" and row["default"] == 3
    assert row["status"] == "UNCALIBRATED" and row["risk_class"] == "TRADING_RULE"
    assert any("zerodha.com" in e["url"] for e in row["evidence"]) and all(e.get("retrieved") for e in row["evidence"])
    levels = rows["rules.option_idea_levels"]["default"]
    assert levels["min_sessions_to_expiry"] == 3 and "exit_days_before_expiry" not in levels
    assert "min_days_to_expiry" not in levels

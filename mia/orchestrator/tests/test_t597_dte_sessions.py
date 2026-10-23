"""T-597 (decision D-22, user 9 Oct 2026): the index-option expiry floor counts NSE TRADING SESSIONS, not calendar days.

Convention (expert panel, docs/reviews/2026-10/postsession-2026-10-09/expert-D19-D22.md): entry day not counted,
expiry day counted, weekends and config/market_calendar.json holidays excluded. Index default 3 sessions
(config/ideas.yaml staged.index_min_sessions_to_expiry), overridable per run through the params dict. T-598 now applies
the same exchange-session counter to stock staged options; T-1592 (24 Oct 2026) set that floor to 3 sessions
(test_t1592_expiry_week_contract.py).

Expiry dates used below are the live Kite list of 9 Oct 2026 (T-591-banknifty.md §1): NIFTY 13 Oct, 19 Oct (Mon; 20 Oct
is an NSE holiday), 27 Oct; BANKNIFTY 27 Oct, 23 Nov (Mon; 24 Nov is a holiday).
"""
from __future__ import annotations

from datetime import date
from types import SimpleNamespace

import market_schedule
from orchestrator.ideas.options import Contract
from orchestrator.ideas.params import load_params
from orchestrator.ideas.staged import choose_staged_contract, expiry_eligible, index_levels

FRI_9_OCT = date(2026, 10, 9)
NIFTY_EXPIRIES = (date(2026, 10, 13), date(2026, 10, 19), date(2026, 10, 27))
BANKNIFTY_EXPIRIES = (date(2026, 10, 27), date(2026, 11, 23))


def chain(root: str, expiries, lot: int, centre: int = 25100, width: int = 400) -> list[Contract]:
    out, token = [], 5000
    for e in expiries:
        for k in range(centre - width, centre + width + 1, 100):
            for side in ("CE", "PE"):
                token += 1
                out.append(Contract(f"{root}{e:%y%b%d}{k}{side}".upper(), token, root, e, float(k), side, lot))
    return out


def staged(**override) -> dict:
    return {**load_params()["staged"], **override}


# ── the helper ───────────────────────────────────────────────────────────────────────────────────────────────

def test_sessions_convention_entry_day_out_expiry_day_in():
    tue = date(2026, 10, 13)
    got = {d.strftime("%a"): market_schedule.trading_sessions_to_expiry(d, tue)
           for d in (date(2026, 10, 7), date(2026, 10, 8), FRI_9_OCT, date(2026, 10, 12), tue)}
    assert got == {"Wed": 4, "Thu": 3, "Fri": 2, "Mon": 1, "Tue": 0}
    assert market_schedule.trading_sessions_to_expiry(date(2026, 10, 14), tue) == 0     # already expired


def test_a_holiday_inside_the_window_is_not_counted():
    assert "2026-10-20" in market_schedule.load().holidays[2026]
    fri, wed = date(2026, 10, 16), date(2026, 10, 21)          # Mon 19, Tue 20 (holiday), Wed 21
    assert market_schedule.trading_sessions_to_expiry(fri, wed) == 2
    assert market_schedule.trading_sessions_to_expiry(fri, wed, holidays={}) == 3       # weekdays only
    # the chooser uses the exchange calendar: 3 weekdays but 2 sessions -> below the floor of 3
    contracts = chain("NIFTY", (wed, date(2026, 10, 27)), 65)
    pick = choose_staged_contract(contracts, 25150.0, "CE", fri, 200.0, staged(), True)
    assert pick.expiry == date(2026, 10, 27)


# ── the index floor ──────────────────────────────────────────────────────────────────────────────────────────

def test_config_default_is_three_sessions_and_the_calendar_key_is_gone():
    block = load_params()["staged"]
    assert block["index_min_sessions_to_expiry"] == 3
    assert "index_min_days_to_expiry" not in block
    assert block["min_days_to_expiry"] == 6                    # compatibility field for saved runs
    assert block["stock_min_sessions_to_expiry"] == 3          # T-1592 (was 5)


def test_friday_entry_on_a_tuesday_weekly_moves_to_the_next_weekly_at_floor_3():
    # Fri -> Tue 13 Oct is 4 calendar days (the old floor of 2 days kept it) but only 2 sessions (Mon, Tue)
    pick = choose_staged_contract(chain("NIFTY", NIFTY_EXPIRIES, 65), 25150.0, "CE", FRI_9_OCT, 200.0, staged(), True)
    assert pick.expiry == date(2026, 10, 19) and pick.strike == 25100


def test_thursday_entry_keeps_the_current_weekly_at_floor_3():
    thu = date(2026, 10, 8)                                    # Fri, Mon, Tue = 3 sessions
    pick = choose_staged_contract(chain("NIFTY", NIFTY_EXPIRIES, 65), 25150.0, "PE", thu, 200.0, staged(), True)
    assert pick.expiry == date(2026, 10, 13) and pick.strike == 25200


def test_banknifty_monthly_at_15_sessions_passes():
    mon = date(2026, 10, 5)                                    # 15 sessions to 27 Oct (20 Oct holiday excluded)
    assert market_schedule.trading_sessions_to_expiry(mon, date(2026, 10, 27)) == 15
    contracts = chain("BANKNIFTY", BANKNIFTY_EXPIRIES, 30, centre=56000)
    assert choose_staged_contract(contracts, 56050.0, "CE", mon, 500.0, staged(), True).expiry == date(2026, 10, 27)
    # exactly at the floor still passes; one session more rolls to the next monthly
    at_floor = staged(index_min_sessions_to_expiry=15)
    assert choose_staged_contract(contracts, 56050.0, "CE", mon, 500.0, at_floor, True).expiry == date(2026, 10, 27)
    above = staged(index_min_sessions_to_expiry=16)
    assert choose_staged_contract(contracts, 56050.0, "CE", mon, 500.0, above, True).expiry == date(2026, 11, 23)


def test_the_per_run_override_changes_the_floor():
    contracts = chain("NIFTY", NIFTY_EXPIRIES, 65)
    two = choose_staged_contract(contracts, 25150.0, "CE", FRI_9_OCT, 200.0, staged(index_min_sessions_to_expiry=2), True)
    assert two.expiry == date(2026, 10, 13)                   # Fri -> Tue = 2 sessions
    seven = staged(index_min_sessions_to_expiry=7)            # 19 Oct = 6 sessions (20 Oct holiday) -> 27 Oct
    assert choose_staged_contract(contracts, 25150.0, "CE", FRI_9_OCT, 200.0, seven, True).expiry == date(2026, 10, 27)
    _, minimum = expiry_eligible(contracts, "CE", FRI_9_OCT, seven, True)
    assert minimum == 7


def test_stock_options_count_sessions_not_calendar_days():
    contracts = chain("RELIANCE", (date(2026, 10, 13), date(2026, 10, 27)), 500, centre=1400, width=100)
    # Fri 9 Oct -> Tue 13 Oct: 4 calendar days (above a 3-day floor) but only 2 sessions (Mon, Tue): refused (T-1592).
    pick = choose_staged_contract(contracts, 1405.0, "CE", FRI_9_OCT, 20.0, staged(), False)
    assert pick.expiry == date(2026, 10, 27)


def test_the_index_plan_reason_names_trading_sessions():
    prev = SimpleNamespace(high=25300.0, low=25000.0, close=25150.0, atr=200.0)   # the fields index_levels reads
    only_today = chain("NIFTY", (date(2026, 10, 13),), 65)
    plan = index_levels("NIFTY 50", prev, [], staged(), only_today, date(2026, 10, 13))
    assert "at least 3 trading sessions to expiry" in plan["contract_reasons"]["CE"]

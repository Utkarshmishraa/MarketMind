"""T-597 (decision D-22, user 9 Oct 2026): the index-option expiry floor counts NSE TRADING SESSIONS, not calendar days.

Convention (expert panel, docs/reviews/2026-10/postsession-2026-10-09/expert-D19-D22.md): entry day not counted,
expiry day counted, weekends and config/market_calendar.json holidays excluded. Index default 3 sessions
(config/ideas.yaml option_levels.index_min_sessions_to_expiry), overridable per run through the params dict; stock
options 3 sessions (T-1592). The one floor helper is options.session_eligible with option_levels.expiry_floor.

Expiry dates used below are the live Kite list of 9 Oct 2026 (T-591-banknifty.md §1): NIFTY 13 Oct, 19 Oct (Mon; 20 Oct
is an NSE holiday), 27 Oct; BANKNIFTY 27 Oct, 23 Nov (Mon; 24 Nov is a holiday).
"""
from __future__ import annotations

from datetime import date

import shared.session
from ideas.ideas.option_levels import expiry_floor
from ideas.ideas.options import session_eligible
from shared.contracts.option_contract import Contract
from shared.contracts.ideas_params import load_params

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


def levels(**override) -> dict:
    return {**load_params()["option_levels"], **override}


def nearest(contracts: list[Contract], side: str, session: date, params: dict, index: bool) -> date:
    """The nearest expiry with at least the floor's sessions left (the one floor helper)."""
    return min(c.expiry for c in session_eligible(contracts, side, session, expiry_floor(params, index)))


# ── the helper ───────────────────────────────────────────────────────────────────────────────────────────────

def test_sessions_convention_entry_day_out_expiry_day_in():
    tue = date(2026, 10, 13)
    got = {d.strftime("%a"): shared.session.trading_sessions_to_expiry(d, tue)
           for d in (date(2026, 10, 7), date(2026, 10, 8), FRI_9_OCT, date(2026, 10, 12), tue)}
    assert got == {"Wed": 4, "Thu": 3, "Fri": 2, "Mon": 1, "Tue": 0}
    assert shared.session.trading_sessions_to_expiry(date(2026, 10, 14), tue) == 0     # already expired


def test_a_holiday_inside_the_window_is_not_counted():
    assert "2026-10-20" in shared.session.load().holidays[2026]
    fri, wed = date(2026, 10, 16), date(2026, 10, 21)          # Mon 19, Tue 20 (holiday), Wed 21
    assert shared.session.trading_sessions_to_expiry(fri, wed) == 2
    assert shared.session.trading_sessions_to_expiry(fri, wed, holidays={}) == 3       # weekdays only
    # the chooser uses the exchange calendar: 3 weekdays but 2 sessions -> below the floor of 3
    contracts = chain("NIFTY", (wed, date(2026, 10, 27)), 65)
    assert nearest(contracts, "CE", fri, levels(), True) == date(2026, 10, 27)


# ── the index floor ──────────────────────────────────────────────────────────────────────────────────────────

def test_config_default_is_three_sessions_and_the_calendar_key_is_gone():
    block = load_params()["option_levels"]
    assert block["index_min_sessions_to_expiry"] == 3
    assert "index_min_days_to_expiry" not in block
    assert block["stock_min_sessions_to_expiry"] == 3          # T-1592 (was 5)


def test_friday_entry_on_a_tuesday_weekly_moves_to_the_next_weekly_at_floor_3():
    # Fri -> Tue 13 Oct is 4 calendar days (the old floor of 2 days kept it) but only 2 sessions (Mon, Tue)
    assert nearest(chain("NIFTY", NIFTY_EXPIRIES, 65), "CE", FRI_9_OCT, levels(), True) == date(2026, 10, 19)


def test_thursday_entry_keeps_the_current_weekly_at_floor_3():
    thu = date(2026, 10, 8)                                    # Fri, Mon, Tue = 3 sessions
    assert nearest(chain("NIFTY", NIFTY_EXPIRIES, 65), "PE", thu, levels(), True) == date(2026, 10, 13)


def test_banknifty_monthly_at_15_sessions_passes():
    mon = date(2026, 10, 5)                                    # 15 sessions to 27 Oct (20 Oct holiday excluded)
    assert shared.session.trading_sessions_to_expiry(mon, date(2026, 10, 27)) == 15
    contracts = chain("BANKNIFTY", BANKNIFTY_EXPIRIES, 30, centre=56000)
    assert nearest(contracts, "CE", mon, levels(), True) == date(2026, 10, 27)
    # exactly at the floor still passes; one session more rolls to the next monthly
    assert nearest(contracts, "CE", mon, levels(index_min_sessions_to_expiry=15), True) == date(2026, 10, 27)
    assert nearest(contracts, "CE", mon, levels(index_min_sessions_to_expiry=16), True) == date(2026, 11, 23)


def test_the_per_run_override_changes_the_floor():
    contracts = chain("NIFTY", NIFTY_EXPIRIES, 65)
    assert nearest(contracts, "CE", FRI_9_OCT, levels(index_min_sessions_to_expiry=2), True) == date(2026, 10, 13)
    seven = levels(index_min_sessions_to_expiry=7)            # 19 Oct = 6 sessions (20 Oct holiday) -> 27 Oct
    assert nearest(contracts, "CE", FRI_9_OCT, seven, True) == date(2026, 10, 27)
    assert expiry_floor(seven, True) == 7


def test_stock_options_count_sessions_not_calendar_days():
    contracts = chain("RELIANCE", (date(2026, 10, 13), date(2026, 10, 27)), 500, centre=1400, width=100)
    # Fri 9 Oct -> Tue 13 Oct: 4 calendar days (above a 3-day floor) but only 2 sessions (Mon, Tue): refused (T-1592).
    assert nearest(contracts, "CE", FRI_9_OCT, levels(), False) == date(2026, 10, 27)


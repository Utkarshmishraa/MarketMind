"""T-1610 (24 Oct 2026): an option idea's contract is picked by NSE trading sessions to expiry with the one floor
helper (options.session_eligible), and the expiry week is the same-day exit window.

Live 21-23 Oct 2026: ``options.min_days_to_expiry`` 7 CALENDAR days gave all 55 cards of this family the November
contract (52 of 54 quoted THIN) while the October contract at the same strike traded about 23x the volume
(docs/reviews/2026-10/t1592-expiry-week-contract.md sections 3, 8 and 9). ``options.exit_days_before_expiry`` 7 would
have closed an October idea at its first bar (at the latest bar of a live pass). Expiries: the Kite NFO list of 21 Oct
2026, 27 Oct (the last Tuesday) and 23 Nov; 20 Oct is an NSE holiday."""
from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest
import yaml

from ideas.ideas import options
from ideas.ideas.option_levels import expiry_floor
from ideas.ideas.options import EXPIRY_WEEK_SESSIONS, choose_contract, same_day_exit_due
from shared.contracts.option_contract import Contract
from shared.contracts.ideas_params import load_params

OCT, NOV = date(2026, 10, 27), date(2026, 11, 23)
FRI_16, MON_19, WED_21, THU_22, FRI_23 = (date(2026, 10, 16), date(2026, 10, 19), date(2026, 10, 21),
                                          date(2026, 10, 22), date(2026, 10, 23))
CONFIG = Path(__file__).resolve().parents[2] / "config"
PARAMS = load_params()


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
    for day in (MON_19, WED_21, THU_22, FRI_23):
        eligible = options.session_eligible(chain(), "PE", day, expiry_floor(PARAMS["option_levels"], False))
        assert min(c.expiry for c in eligible) == choose_contract(chain(), 509.5, "PE", day, PARAMS).expiry
    with pytest.raises(KeyError):   # a missing key fails, no code default
        choose_contract(chain(), 509.5, "PE", WED_21, {"options": {}})


def test_same_day_exit_window_is_the_expiry_week():
    assert EXPIRY_WEEK_SESSIONS == 4   # NSE Clearing 009/2020: delivery margin from E-4
    assert [same_day_exit_due(d, OCT) for d in (FRI_16, MON_19, WED_21, THU_22)] == [False, False, True, True]
    assert not same_day_exit_due(FRI_23, NOV)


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

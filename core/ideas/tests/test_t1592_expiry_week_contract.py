"""T-1592 (24 Oct 2026): in the roll week a stock option keeps the current-month contract on E-4 and E-3 and takes the
next month from E-2 (config/ideas.yaml option_levels.stock_min_sessions_to_expiry 3, was 5; the one floor helper
options.session_eligible with option_levels.expiry_floor).

Live 21-23 Oct 2026: every stock-option card named the November contract (the E-5 floor skipped October from Wed 21 Oct)
and 377 of 439 quoted entry cards were THIN; the October contract at the same strike traded about 23x the volume
(docs/reviews/2026-10/t1592-expiry-week-contract.md). Expiries are the Kite NFO list of 21 Oct 2026: 27 Oct (the last
Tuesday) and 23 Nov (Mon; Tue 24 Nov is an NSE holiday). Sessions: entry day not counted, expiry day counted, 20 Oct
holiday excluded (shared.session.trading_sessions_to_expiry)."""
from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest
import yaml

import shared.session
from ideas.ideas.option_levels import expiry_floor
from ideas.ideas.options import EXPIRY_WEEK_SESSIONS, expiry_week_notice, session_eligible, sessions_to_expiry
from shared.contracts.option_contract import Contract
from shared.contracts.ideas_params import load_params

OCT, NOV = date(2026, 10, 27), date(2026, 11, 23)
MON_19, WED_21, THU_22, FRI_23 = date(2026, 10, 19), date(2026, 10, 21), date(2026, 10, 22), date(2026, 10, 23)
REGISTRY = Path(__file__).resolve().parents[2] / "config" / "settings_registry.yaml"


def hindzinc() -> list[Contract]:
    """HINDZINC around the 22 Oct card (HINDZINC26NOV500PE at spot 509.5): both months, strikes 490-530, lot 1225."""
    out, token = [], 100
    for expiry, tag in ((OCT, "OCT"), (NOV, "NOV")):
        for strike in range(490, 531, 10):
            for side in ("CE", "PE"):
                token += 1
                out.append(Contract(f"HINDZINC26{tag}{strike}{side}", token, "HINDZINC", expiry, float(strike), side,
                                    1225))
    return out


def levels(**override) -> dict:
    return {**load_params()["option_levels"], **override}


def nearest(day: date, params: dict) -> date:
    return min(c.expiry for c in session_eligible(hindzinc(), "PE", day, expiry_floor(params, False)))


def test_the_sessions_of_the_roll_week():
    left = {d: shared.session.trading_sessions_to_expiry(d, OCT) for d in (MON_19, WED_21, THU_22, FRI_23)}
    assert left == {MON_19: 5, WED_21: 4, THU_22: 3, FRI_23: 2}


@pytest.mark.parametrize("day, expiry", [(MON_19, OCT), (WED_21, OCT), (THU_22, OCT), (FRI_23, NOV)])
def test_current_month_on_e4_and_e3_next_month_from_e2(day, expiry):
    assert nearest(day, levels()) == expiry


def test_the_old_five_session_floor_named_november_on_21_and_22_oct():
    old = levels(stock_min_sessions_to_expiry=5)
    for day in (WED_21, THU_22):
        assert nearest(day, old) == NOV
    assert nearest(WED_21, levels()) == OCT


def test_the_floor_is_read_from_config_without_a_code_default():
    params = levels()
    assert params["stock_min_sessions_to_expiry"] == 3
    del params["stock_min_sessions_to_expiry"]
    with pytest.raises(KeyError):
        expiry_floor(params, False)


def test_index_floor_is_unchanged():
    assert load_params()["option_levels"]["index_min_sessions_to_expiry"] == 3


def test_a_contract_inside_the_e4_window_carries_the_expiry_week_notice():
    left = {d: sessions_to_expiry(d, OCT) for d in (MON_19, WED_21, THU_22)}
    assert left == {MON_19: 5, WED_21: 4, THU_22: 3} and EXPIRY_WEEK_SESSIONS == 4   # NSE Clearing 009/2020: from E-4
    e4 = expiry_week_notice(left[WED_21])
    assert "E-4" in e4 and "Exit the same day" in e4 and "blocked on E-1" in e4
    assert "E-3" in expiry_week_notice(left[THU_22])
    assert left[MON_19] > EXPIRY_WEEK_SESSIONS                                   # E-5: outside the window


def test_registry_row_is_uncalibrated_with_broker_evidence():
    rows = {r["id"]: r for r in yaml.safe_load(REGISTRY.read_text(encoding="utf-8"))["settings"]}
    row = rows["rules.option_levels_stock_min_sessions_to_expiry"]
    assert row["source"]["path"] == "option_levels.stock_min_sessions_to_expiry" and row["default"] == 3
    assert row["status"] == "UNCALIBRATED" and row["risk_class"] == "TRADING_RULE"
    assert any("zerodha.com" in e["url"] for e in row["evidence"])
    assert rows["rules.option_levels"]["default"]["stock_min_sessions_to_expiry"] == 3

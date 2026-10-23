"""T-1592 (24 Oct 2026): in the roll week a stock-option card keeps the current-month contract on E-4 and E-3 and takes
the next month from E-2 (config/ideas.yaml staged.stock_min_sessions_to_expiry 3, was 5).

Live 21-23 Oct 2026: every stock-option card named the November contract (for staged cards the E-5 floor skipped October from Wed 21 Oct)
and 377 of 439 quoted entry cards were THIN; the October contract at the same strike traded about 23x the volume
(docs/reviews/2026-10/t1592-expiry-week-contract.md). Expiries are the Kite NFO list of 21 Oct 2026: 27 Oct (the last
Tuesday) and 23 Nov (Mon; Tue 24 Nov is an NSE holiday). Sessions: entry day not counted, expiry day counted, 20 Oct
holiday excluded (market_schedule.trading_sessions_to_expiry)."""
from __future__ import annotations

from datetime import date, datetime
from pathlib import Path

import pytest
import yaml

import market_schedule
from orchestrator.ideas.equity import DailyContext
from orchestrator.ideas.options import Contract
from orchestrator.ideas.params import load_params
from orchestrator.ideas.series import IST
from orchestrator.ideas.staged import (EXPIRY_WEEK_SESSIONS, STOCK_OPTION_CARRY_NOTICE, _approaching_only,
                                       choose_staged_contract, expiry_eligible, stock_card_notices)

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


def staged(**override) -> dict:
    return {**load_params()["staged"], **override}


def test_the_sessions_of_the_roll_week():
    left = {d: market_schedule.trading_sessions_to_expiry(d, OCT) for d in (MON_19, WED_21, THU_22, FRI_23)}
    assert left == {MON_19: 5, WED_21: 4, THU_22: 3, FRI_23: 2}


@pytest.mark.parametrize("day, expiry", [(MON_19, OCT), (WED_21, OCT), (THU_22, OCT), (FRI_23, NOV)])
def test_current_month_on_e4_and_e3_next_month_from_e2(day, expiry):
    pick = choose_staged_contract(hindzinc(), 509.5, "PE", day, 16.3, staged(), False)
    assert pick.expiry == expiry and pick.strike == 500.0     # same first-OTM strike, only the month changes


def test_the_old_five_session_floor_named_november_on_21_and_22_oct():
    old = staged(stock_min_sessions_to_expiry=5)
    for day in (WED_21, THU_22):
        assert choose_staged_contract(hindzinc(), 509.5, "PE", day, 16.3, old, False).tradingsymbol \
            == "HINDZINC26NOV500PE"
    assert choose_staged_contract(hindzinc(), 509.5, "PE", WED_21, 16.3, staged(), False).tradingsymbol \
        == "HINDZINC26OCT500PE"


def test_the_floor_is_read_from_config_without_a_code_default():
    params = staged()
    assert params["stock_min_sessions_to_expiry"] == 3
    del params["stock_min_sessions_to_expiry"]
    with pytest.raises(KeyError):
        expiry_eligible(hindzinc(), "PE", WED_21, params, False)


def test_index_floor_is_unchanged():
    assert load_params()["staged"]["index_min_sessions_to_expiry"] == 3


def test_a_card_inside_the_e4_window_carries_the_expiry_week_notice():
    oct_pe = next(c for c in hindzinc() if c.tradingsymbol == "HINDZINC26OCT500PE")
    nov_pe = next(c for c in hindzinc() if c.tradingsymbol == "HINDZINC26NOV500PE")
    e4 = stock_card_notices(oct_pe, WED_21)
    assert e4[0] == STOCK_OPTION_CARRY_NOTICE and len(e4) == 2
    assert "E-4" in e4[1] and "Exit the same day" in e4[1] and "blocked on E-1" in e4[1]
    assert "E-3" in stock_card_notices(oct_pe, THU_22)[1]
    assert stock_card_notices(oct_pe, MON_19) == [STOCK_OPTION_CARRY_NOTICE]   # E-5: outside the window
    assert stock_card_notices(nov_pe, FRI_23) == [STOCK_OPTION_CARRY_NOTICE]   # next month: far from expiry
    assert EXPIRY_WEEK_SESSIONS == 4                                           # NSE Clearing 109/2018: from E-4


def test_an_approaching_card_on_e4_names_october_and_says_exit_the_same_day():
    prev = DailyContext(symbol="HINDZINC", session=date(2026, 10, 20), open=522, high=530, low=520.6, close=521,
                        volume=1000, ema9=525, ema20=526, ema50=520, ema200=480, rsi=40, atr=16.3, macd_hist=-1,
                        volume_ratio=1.0, avg_volume20=1000, turnover_cr=50, hh20=540, hh50=560, hh252=600, ll20=500,
                        ll50=480, low3=515, high3=535, ret20=-0.02, sessions=300)
    approach = (datetime(2026, 10, 21, 10, 0, tzinfo=IST), 509.5, 0.2, 1.4)
    ideas = _approaching_only("HINDZINC", "PE", prev, WED_21, approach, hindzinc(), staged(), False,
                              clock_at=approach[0])
    assert len(ideas) == 1
    assert ideas[0].contract["tradingsymbol"] == "HINDZINC26OCT500PE"
    assert any(r.startswith("Expiry week: 4 trading sessions") for r in ideas[0].reasons)


def test_registry_row_is_uncalibrated_with_broker_evidence():
    rows = {r["id"]: r for r in yaml.safe_load(REGISTRY.read_text(encoding="utf-8"))["settings"]}
    row = rows["rules.staged_stock_min_sessions_to_expiry"]
    assert row["source"]["path"] == "staged.stock_min_sessions_to_expiry" and row["default"] == 3
    assert row["status"] == "UNCALIBRATED" and row["risk_class"] == "TRADING_RULE"
    assert any("zerodha.com" in e["url"] for e in row["evidence"])
    assert rows["rules.staged_levels"]["default"]["stock_min_sessions_to_expiry"] == 3

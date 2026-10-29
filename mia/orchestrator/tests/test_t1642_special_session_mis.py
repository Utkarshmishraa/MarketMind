"""T-1642: Zerodha's MIS square-off times in broker_rules.yaml are regular-session times (support page, verified
24 Oct 2026). No Zerodha notice for the Muhurat session of Sun 8 Nov 2026 was published when checked on 24 Oct 2026
(marketintel bulletin, z-connect updates, the support page), so on that day the square-off is UNAVAILABLE and no cash
short is planned (fail closed). Before T-1642 the regular 15:26 / 15:12 were applied inside the 14:20-15:40 session.
"""
from __future__ import annotations

from datetime import date, datetime

import pytest

from orchestrator import option_guide as og
from market_contracts import option_facts
from orchestrator.ideas import cash_short
from orchestrator.tests.test_option_guide import cfg

MUHURAT, MON = date(2026, 11, 8), date(2026, 11, 9)


def facts(day: date, hh: int, mm: int) -> dict:
    return option_facts.time_facts(expiry=date(2026, 11, 17), now=datetime(day.year, day.month, day.day, hh, mm, tzinfo=og.IST),
                         cfg=cfg(), product="MIS", strike=25000, side="CE", spot=25000, iv_pct=12, lot=65, one_r=3000)


def test_muhurat_mis_square_off_is_unavailable_not_the_regular_time():
    f = facts(MUHURAT, 14, 30)
    assert f["mis_square_off_at"] is None and f["minutes_to_mis_square_off"] is None
    assert "Muhurat" in f["unavailable"]["mis_square_off"] and "not published" in f["unavailable"]["mis_square_off"]
    assert f["fo_close_at"] == "15:40"                                 # the session's own close still shows
    assert facts(MON, 10, 0)["mis_square_off_at"] == "15:26"           # regular session: the cited broker time


def test_no_cash_short_is_planned_on_muhurat():
    with pytest.raises(ValueError, match="special session"):
        cash_short.square_off_time(MUHURAT)
    assert cash_short.square_off_time(MON).strftime("%H:%M") == "15:12"

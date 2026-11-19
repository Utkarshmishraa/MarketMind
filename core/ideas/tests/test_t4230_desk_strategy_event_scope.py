"""T-4230 (from T-4219): the Desk strategy ideas read the event list in-process and showed an industry-scoped release (the EIA's
Weekly Petroleum Status Report) on every name, while Trades > Portfolio risk already cut it (event_risk.moves_name). The
in-process read now goes through the same one rule, with the same one industry read (shared.contracts.industry_members).
SIMULATED answers; no network (httpx.get is replaced), fixed clock."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import httpx
import pytest

from ideas.ideas.strategy_ideas import live
from shared.contracts import event_risk as er

IST = timezone(timedelta(hours=5, minutes=30))
NOW = datetime(2026, 11, 19, 11, 0, tzinfo=IST)
EIA = {"date": "2026-11-25", "time": "21:00", "kind": "OTHER", "release": "US_EIA_WPSR", "symbol": None,
       "label": "US EIA Weekly Petroleum Status Report", "key": "US_EIA_WPSR"}
GDP = {"date": "2026-11-30", "time": None, "kind": "OTHER", "release": "IN_GDP", "symbol": None,
       "label": "India GDP Q2 FY2026-27 estimates (MoSPI, planned date)", "key": "IN_GDP"}
MEMBERS = [{"symbol": "BAJAJFINSV", "sector": "FINANCIAL SERVICES"}, {"symbol": "ONGC", "sector": "OIL GAS & CONSUMABLE FUELS"}]


class _Answer:
    status_code = 200

    def __init__(self, body):
        self.body = body

    def json(self):
        return self.body


@pytest.fixture(autouse=True)
def member_list(monkeypatch):
    live.INDUSTRY.clear()
    monkeypatch.setattr(httpx, "get", lambda url, params, timeout: _Answer({"members": MEMBERS}))
    yield
    live.INDUSTRY.clear()


def _body(*names):
    return {"contract": er.CONTRACT, "symbols": {n: {"state": "OK", "scheduled": [EIA, GDP]} for n in names}}


def _keys(body, name):
    return [e["key"] for e in body["symbols"][name]["scheduled"]]


def test_the_petroleum_report_is_not_a_strategy_event_of_a_bank_or_a_financial_index():
    out = live.scope_events(_body("BAJAJFINSV", "BANKNIFTY", "FINNIFTY"), NOW)
    for name in out["symbols"]:
        assert _keys(out, name) == ["IN_GDP"], name        # old: ["US_EIA_WPSR", "IN_GDP"] on every name


def test_it_stays_on_an_oil_and_gas_name_and_on_a_broad_index_and_every_other_release_stays_everywhere():
    out = live.scope_events(_body("ONGC", "NIFTY"), NOW)
    assert _keys(out, "ONGC") == ["US_EIA_WPSR", "IN_GDP"]
    assert _keys(out, "NIFTY") == ["US_EIA_WPSR", "IN_GDP"]   # a broad index: not known to be unmoved


def test_a_member_list_that_cannot_be_read_keeps_every_event(monkeypatch):
    def down(url, params, timeout):
        raise httpx.ConnectError("down")
    monkeypatch.setattr(httpx, "get", down)
    out = live.scope_events(_body("BAJAJFINSV"), NOW)
    assert _keys(out, "BAJAJFINSV") == ["US_EIA_WPSR", "IN_GDP"]   # doubt hides nothing

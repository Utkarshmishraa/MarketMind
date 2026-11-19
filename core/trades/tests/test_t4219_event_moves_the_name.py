"""T-4219 (live 19 Nov 2026, Trades > Portfolio risk): "US EIA Weekly Petroleum Status Report" was the next event of
BAJAJFINSV (13 events) and BANKNIFTY (18 events), names it does not move.

Root cause: the ideas event read lists every macro release for every name (an event with no owner symbol applies to all),
and the Portfolio risk list and the carry check both took that list as it came. Fix: ONE rule, ``event_risk.moves_name``,
applied where the trades service reads the events (``ideas_event_risk``, the one entry of Portfolio risk, the carry check
and the strategy workbench): a release about one industry (the EIA's petroleum report) stays only on names of that
industry; every other release stays on every name; a name whose industry is not known keeps every event.

No network (httpx.get is replaced), SIMULATED answers."""
from __future__ import annotations

from datetime import date, datetime, timezone

import pytest

from shared.contracts import event_risk as er
from trades import strategy_workbench as wb

NOW = datetime(2026, 11, 19, 11, 0, tzinfo=timezone.utc)
EIA = {"date": "2026-11-25", "time": "21:00", "kind": "OTHER", "release": "US_EIA_WPSR", "symbol": None,
       "label": "US EIA Weekly Petroleum Status Report", "key": "US_EIA_WPSR"}
GDP = {"date": "2026-11-30", "time": None, "kind": "OTHER", "release": "IN_GDP", "symbol": None,
       "label": "India GDP Q2 FY2026-27 estimates (MoSPI, planned date)", "key": "IN_GDP"}
MEMBERS = [{"symbol": "BAJAJFINSV", "sector": "FINANCIAL SERVICES"}, {"symbol": "ONGC", "sector": "OIL GAS & CONSUMABLE FUELS"}]


class _Answer:
    def __init__(self, body, status=200):
        self.body, self.status_code = body, status

    def raise_for_status(self):
        return None

    def json(self):
        return self.body


@pytest.fixture()
def ideas(monkeypatch):
    members = {"answer": _Answer({"members": MEMBERS})}

    def get(url, params, timeout):
        if url.endswith("/kite/dashboard/members"):
            return members["answer"]
        symbols = params["symbols"].split(",")
        return _Answer({"contract": er.CONTRACT, "symbols": {s: {"state": "OK", "scheduled": [EIA, GDP]} for s in symbols}})
    monkeypatch.setattr(wb.httpx, "get", get)
    wb._EVENT_CACHE.clear()
    wb._MEMBERS.update(day=None, by_symbol={})
    yield members
    wb._EVENT_CACHE.clear()
    wb._MEMBERS.update(day=None, by_symbol={})


def _read(*names):
    return wb.ideas_event_risk(list(names), date(2026, 11, 30), NOW, NOW)["symbols"]


def _keys(entry):
    return [e["key"] for e in entry["scheduled"]]


def test_the_petroleum_report_is_not_an_event_of_a_bank_or_a_financial_index(ideas):
    out = _read("BAJAJFINSV", "BANKNIFTY", "FINNIFTY")
    for name in out:
        assert _keys(out[name]) == ["IN_GDP"], name                    # old: ["US_EIA_WPSR", "IN_GDP"]


def test_the_petroleum_report_stays_on_an_oil_and_gas_name_and_every_other_release_on_every_name(ideas):
    out = _read("ONGC", "NIFTY")
    assert _keys(out["ONGC"]) == ["US_EIA_WPSR", "IN_GDP"]
    assert _keys(out["NIFTY"]) == ["US_EIA_WPSR", "IN_GDP"]            # a broad index: not known to be unmoved


def test_a_name_with_no_known_industry_keeps_every_event(ideas):
    ideas["answer"] = _Answer({}, status=503)                          # the member list could not be read
    out = _read("BAJAJFINSV")
    assert _keys(out["BAJAJFINSV"]) == ["US_EIA_WPSR", "IN_GDP"]       # doubt hides nothing
    ideas["answer"] = _Answer({"members": MEMBERS})
    wb._EVENT_CACHE.clear()
    assert _keys(_read("BAJAJFINSV")["BAJAJFINSV"]) == ["IN_GDP"]      # the failed read was not kept


def test_the_rule_reads_no_industry_when_no_release_is_industry_scoped(ideas):
    def never(root):
        raise AssertionError("no industry should be asked")
    body = {"contract": er.CONTRACT, "symbols": {"X": {"state": "OK", "scheduled": [GDP]}, "Y": {"state": "OK"}}}
    assert er.scope_inputs(body, never) == body
    assert er.moves_name(EIA, "RELIANCE", "Oil Gas & Consumable Fuels") and not er.moves_name(EIA, "TCS", "Information Technology")

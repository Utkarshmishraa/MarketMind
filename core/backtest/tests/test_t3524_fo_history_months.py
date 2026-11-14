"""T-3524: the F&O membership history back to the research development start, month by month.

Fixture NSE F&O bhavcopy files (legacy 2018 layout) with an injected exchange calendar, no data root, no network, no Kite.
Fails on the old code: the history had no month table (a month with no file was bridged from the files around it, so a
stock in January and March counted as a February member), and a vanished-then-new symbol pair was never flagged.
"""
from __future__ import annotations

import json
from datetime import date
from types import SimpleNamespace

import pytest

from backtest import research_rules as rr
from backtest.core import data, fo_history
from backtest.tests.test_t3448_fo_membership_history import _legacy
from backtest.tools import fo_monthly_list as tool

JAN, FEB, MAR, APR = "25-Jan-2018", "22-Feb-2018", "28-Mar-2018", "26-Apr-2018"
SESSIONS = {date(2018, 1, 2), date(2018, 1, 3), date(2018, 2, 1), date(2018, 3, 1), date(2018, 3, 2)}


@pytest.fixture
def built(tmp_path, monkeypatch):
    """Files on 2-3 Jan and 1-2 Mar 2018; 1 Feb (a session) has none. KEEP: in F&O throughout. LEFTCO: no new far month
    from 3 Jan (excluded), contracts to 22 Feb, gone after. OLDNAME on 2 Jan, NEWNAME from 3 Jan: a rename candidate."""
    folder = tmp_path / "fo"
    folder.mkdir()
    near, full = [JAN, FEB], [JAN, FEB, MAR]
    _legacy(folder, "2018-01-02", {"KEEP": near, "LEFTCO": near, "OLDNAME": near})
    _legacy(folder, "2018-01-03", {"KEEP": full, "LEFTCO": near, "NEWNAME": full})   # LEFTCO: no new far month
    _legacy(folder, "2018-03-01", {"KEEP": [MAR, APR, "31-May-2018"], "NEWNAME": [MAR, APR, "31-May-2018"]})
    _legacy(folder, "2018-03-02", {"KEEP": [MAR, APR, "31-May-2018"], "NEWNAME": [MAR, APR, "31-May-2018"]})
    out = tmp_path / "fo_list_monthly.json"
    monkeypatch.setattr(tool, "_sessions", lambda first, last: SESSIONS)
    assert tool.main(["--dir", str(folder), "--out", str(out), "--months-from", "2017-12"]) == 0
    monkeypatch.setattr(data, "_FO_LISTS", {})
    return out


def _payload(out):
    return json.loads(out.read_text(encoding="utf-8"))


def _history(out) -> fo_history.History:
    return fo_history.History(_payload(out)["history"])


def test_bhavcopy_rows_become_membership_by_month(built):
    months = _payload(built)["history"]["months"]
    assert months == {"2017-12": {"files": 0, "status": "UNKNOWN"}, "2018-01": {"files": 2, "status": "COMPLETE"},
                      "2018-02": {"files": 0, "status": "UNKNOWN"}, "2018-03": {"files": 2, "status": "COMPLETE"}}
    h = _history(built)
    assert h.members_on(date(2018, 1, 2)) == {"KEEP", "LEFTCO", "OLDNAME"}
    assert h.members_on(date(2018, 3, 1)) == {"KEEP", "NEWNAME"}
    summary = fo_history.report(h)["months"]
    assert summary["count"] == {"COMPLETE": 2, "FILES_WITH_GAPS": 0, "UNKNOWN": 2}
    assert summary["unknown"] == ["2017-12", "2018-02"] and summary["known_without_break_from"] == "2018-03"


def test_a_missing_month_stays_unknown_never_bridged(built, tmp_path):
    """KEEP is in the January and the March files; February had no file, so February has no answer at all."""
    h = _history(built)
    assert h.month_status(date(2018, 2, 1)) == fo_history.UNKNOWN
    assert h.members_on(date(2018, 2, 1)) is None and h.uncertain_on(date(2018, 2, 15)) is None
    assert h.members_on(date(2017, 12, 29)) is None                          # before the first file: unknown too
    gaps = fo_history.month_coverage([date(2018, 1, 2)], "2018-01", None)    # no calendar: every weekday may be a session
    assert gaps["2018-01"]["status"] == fo_history.FILES_WITH_GAPS and "2018-01-01" in gaps["2018-01"]["no_file"]
    cache = SimpleNamespace(contracts=lambda as_of=None: {"KEEP": []})
    spec = {"research_rules": True, "monthly_list": {"file": str(built), "until": "2026-10-13"}}
    d = rr.Data(cache, {"development": ["2018-01-02"], "holdout_from": "2026-01-01"}, None, tmp_path,
                {"engine": {"modelled": {"fo_membership": spec}}})
    d.use_fo_membership()
    events = [{"signal_day": s, "symbol": "KEEP"} for s in ("2018-01-03", "2018-02-01", "2018-03-02")]
    assert [e["signal_day"] for e in d.keep_members("KEEP", events)] == ["2018-01-03", "2018-03-02"]
    assert dict(d.fo_counts) == {"member": 2, "no_file_month": 1}


def test_a_stock_that_left_fo_is_excluded_afterwards(built):
    h = _history(built)
    row = next(r for r in h.rows if r["symbol"] == "LEFTCO" and r["instrument"] == fo_history.FUTSTK)
    assert row["effective_to"] == "2018-01-02" and row["reason"]["out"] == "EXCLUDED"
    assert row["last_tradable_expiry"] == "2018-02-22"
    assert "LEFTCO" not in h.members_on(date(2018, 1, 3), fo_history.MEMBER)
    assert "LEFTCO" in h.members_on(date(2018, 1, 3))                       # its open contracts still trade
    assert "LEFTCO" not in h.members_on(date(2018, 3, 1)) and "LEFTCO" not in h.uncertain_on(date(2018, 3, 1))


def test_a_vanished_symbol_with_a_new_one_next_day_is_a_rename_candidate_not_applied(built):
    payload = _payload(built)
    got = payload["history"]["rename_candidates"]
    assert {(c["old"], c["new"], c["status"]) for c in got} == {("OLDNAME", "NEWNAME", "UNCONFIRMED")}
    h = _history(built)
    assert "OLDNAME" not in h.members_on(date(2018, 3, 1)) and "NEWNAME" not in h.members_on(date(2018, 1, 2))


def test_a_year_with_a_missing_month_is_not_complete_and_names_the_month(built):
    """T-3577: the year's "complete" came from the source kind alone (bhavcopy -> True) though February had no file."""
    year = fo_history.report(_history(built))["per_year"][2018]
    assert year["source"] == fo_history.BHAVCOPY and year["complete"] is False
    assert year["incomplete_months"] == {"2018-02": fo_history.UNKNOWN}
    whole = {"2018-01": {"status": "COMPLETE"}, "2018-02": {"status": "FILES_WITH_GAPS"}, "2018-03": {"status": "COMPLETE"}}
    assert fo_history._year_gaps(whole, date(2018, 1, 2), date(2018, 3, 2)) == {"2018-02": fo_history.FILES_WITH_GAPS}
    assert fo_history._year_gaps(whole, date(2018, 3, 1), date(2018, 3, 30)) == {}
    assert fo_history._year_gaps({}, date(2018, 1, 2), date(2018, 3, 2)) is None   # no month table: never complete

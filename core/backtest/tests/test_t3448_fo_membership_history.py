"""T-3448: the point-in-time F&O stock membership (backtest.core.fo_history, built into the one fo_list_monthly.json by
backtest.tools.fo_monthly_list) and its use by the research rules' FNO_STOCKS universe.

Fixture NSE F&O bhavcopy files (legacy 2017 and UDiFF 2024 layouts), a fixed clock, no data root, no network, no Kite.
Fails on the old code: the research rules applied TODAY's F&O list to 2017 (a stock that joined in 2024 traded in 2017, one
that left in 2017 never did), and there was no membership history, member / tradable split or uncertain flag.
"""
from __future__ import annotations

import json
import zipfile
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest

from backtest import research_rules as rr
from backtest.core import data, fo_history
from backtest.tools import fo_monthly_list as tool

LEGACY = "INSTRUMENT,SYMBOL,EXPIRY_DT,STRIKE_PR,OPTION_TYP,CLOSE,TIMESTAMP"
UDIFF = "TradDt,FinInstrmTp,TckrSymb,XpryDt,StrkPric,OptnTp"
MAR, APR, MAY, JUN = "30-Mar-2017", "27-Apr-2017", "25-May-2017", "29-Jun-2017"


def _legacy(folder: Path, day: str, stocks: dict[str, list[str]]) -> None:
    """fo<DD><MON><YYYY>bhav.csv.zip: each stock's futures and one option per expiry, an index future that is never a stock."""
    stamp = date.fromisoformat(day).strftime("%d-%b-%Y").upper()
    rows = [LEGACY, f"FUTIDX,NIFTY,{MAR},0,XX,9000,{stamp}"]
    for sym, expiries in stocks.items():
        rows += [f"FUTSTK,{sym},{e},0,XX,100,{stamp}" for e in expiries]
        rows += [f"OPTSTK,{sym},{e},100,CE,5,{stamp}" for e in expiries]
    name = f"fo{date.fromisoformat(day).strftime('%d%b%Y').upper()}bhav.csv"
    with zipfile.ZipFile(folder / f"{name}.zip", "w") as zf:
        zf.writestr(name, "\n".join(rows) + "\n")


def _udiff(folder: Path, day: str, stocks: dict[str, list[str]]) -> None:
    rows = [UDIFF, f"{day},IDF,NIFTY,2024-07-25,,"]
    for sym, expiries in stocks.items():
        rows += [f"{day},STF,{sym},{e},," for e in expiries] + [f"{day},STO,{sym},{e},100,CE" for e in expiries]
    name = f"BhavCopy_NSE_FO_0_0_0_{day.replace('-', '')}_F_0000.csv"
    with zipfile.ZipFile(folder / f"{name}.zip", "w") as zf:
        zf.writestr(name, "\n".join(rows) + "\n")


@pytest.fixture
def built(tmp_path, monkeypatch):
    """OLDCO: in F&O on 1-2 Mar 2017, no new far month after the March expiry (wind-down), contracts to 25 May 2017, gone
    after. NEWCO: first in F&O in 2024 (today's list). KEEP: in F&O throughout."""
    folder = tmp_path / "fo"
    folder.mkdir()
    full = [MAR, APR, MAY]
    _legacy(folder, "2017-03-01", {"KEEP": full, "OLDCO": full})
    _legacy(folder, "2017-03-02", {"KEEP": full, "OLDCO": full})
    _legacy(folder, "2017-03-31", {"KEEP": [APR, MAY, JUN], "OLDCO": [APR, MAY]})
    _legacy(folder, "2017-04-20", {"KEEP": [APR, MAY, JUN], "OLDCO": [APR, MAY]})   # T-3524: April has a file (else UNKNOWN)
    _legacy(folder, "2017-05-26", {"KEEP": ["29-Jun-2017", "27-Jul-2017", "31-Aug-2017"]})
    _udiff(folder, "2024-07-08", {"KEEP": ["2024-07-25", "2024-08-29", "2024-09-26"],
                                  "NEWCO": ["2024-07-25", "2024-08-29", "2024-09-26"]})
    out = tmp_path / "fo_list_monthly.json"
    monkeypatch.setattr(tool, "_sessions", lambda first, last: None)   # weekday rule: no calendar read in the test
    assert tool.main(["--dir", str(folder), "--out", str(out)]) == 0
    monkeypatch.setattr(data, "_FO_LISTS", {})
    return out


def _history(out: Path) -> fo_history.History:
    return fo_history.History(json.loads(out.read_text(encoding="utf-8"))["history"])


def _row(out: Path, symbol: str, instrument: str = fo_history.FUTSTK) -> dict:
    rows = json.loads(out.read_text(encoding="utf-8"))["history"]["rows"]
    return next(r for r in rows if r["symbol"] == symbol and r["instrument"] == instrument)


# ------------------------------------------------------------------------------------------------- the history

def test_2017_members_are_the_2017_stocks_not_todays_list(built):
    h = _history(built)
    todays_list = {"KEEP", "NEWCO"}                                    # what the research rules used for 2017 before
    assert h.members_on(date(2017, 3, 1)) == {"KEEP", "OLDCO"} != todays_list
    assert "NEWCO" not in h.ever(date(2017, 1, 1), date(2017, 12, 31), sure=True)
    assert "NEWCO" in h.ever(date(2017, 1, 1), date(2017, 12, 31))       # possibly: it joined some day after 26 May 2017
    assert h.members_on(date(2024, 7, 8)) == {"KEEP", "NEWCO"}
    assert h.members_on(date(2016, 12, 30)) is None                     # before the first file: no answer, never today's list


def test_membership_ends_before_tradability(built):
    """No new far month after the March expiry: OLDCO stopped being a member, its open contracts traded to 25 May 2017."""
    h, row = _history(built), _row(built, "OLDCO")
    assert row["effective_to"] == "2017-03-02" and row["reason"]["out"] == "EXCLUDED"
    assert row["last_tradable_expiry"] == "2017-05-25" == row["tradable_to"]
    assert "OLDCO" not in h.members_on(date(2017, 3, 31), fo_history.MEMBER)
    assert "OLDCO" in h.members_on(date(2017, 3, 31), fo_history.TRADABLE)
    assert "OLDCO" in h.members_on(date(2017, 5, 25)) and "OLDCO" not in h.members_on(date(2017, 5, 26))


def test_a_change_between_two_files_is_bracketed_never_invented(built):
    h, old, new = _history(built), _row(built, "OLDCO"), _row(built, "NEWCO")
    assert old["to_bracket"] == ["2017-03-02", "2017-03-30"]            # the files show 2 Mar member, 31 Mar not
    assert "OLDCO" in h.uncertain_on(date(2017, 3, 15), fo_history.MEMBER)
    assert "OLDCO" not in h.members_on(date(2017, 3, 15), fo_history.MEMBER)
    assert new["effective_from"] == "2024-07-08" and new["from_bracket"] == ["2017-05-27", "2024-07-08"]
    assert "NEWCO" in h.uncertain_on(date(2017, 5, 29)) and "NEWCO" not in h.members_on(date(2017, 5, 29))
    assert h.members_on(date(2020, 1, 1)) is None and h.month_status(date(2020, 1, 1)) == fo_history.UNKNOWN   # T-3524: no file
    first = _row(built, "KEEP")
    assert first["from_bracket"] == [None, "2017-03-01"] and first["reason"]["in"] == "IN_FO_AT_DATA_START"


def test_the_monthly_lists_stay_and_keep_only_days_that_changed(built):
    payload = json.loads(built.read_text(encoding="utf-8"))
    assert list(payload["lists"]) == ["2017-03-01", "2017-05-26", "2024-07-08"]   # 2 and 31 Mar: same stocks as 1 Mar
    fo_list = data.fo_monthly_list({"file": str(built)})
    assert fo_list.in_force(date(2017, 3, 20)) == {"KEEP", "OLDCO"} and fo_list.history is not None


def test_report_counts_years_names_that_left_and_names_without_bars(built):
    got = fo_history.report(_history(built), have_bars={"KEEP", "NEWCO"})
    assert got["per_year"][2017]["stocks"] == 2 and got["per_year"][2017]["complete"] is False   # T-3577: months lack files
    assert got["per_year"][2017]["incomplete_months"]["2017-06"] == fo_history.UNKNOWN
    assert [(x["symbol"], x["reason"], x["uncertain"]) for x in got["left"]] == [("OLDCO", "EXCLUDED", True)]
    assert got["missing_data"] == ["OLDCO"]
    assert got["sebi_2024"]["circular"] == "SEBI/HO/MRD/MRD-PoD-2/P/CIR/2024/116" and "never applied" in got["sebi_2024"]["use"]


def test_a_circular_sets_a_bracketed_date_and_a_contradiction_is_listed_not_applied(built):
    rows = json.loads(built.read_text(encoding="utf-8"))["history"]["rows"]
    cite = {"url": "https://archives.nseindia.com/content/circulars/FAOPX.pdf", "title": "fixture", "retrieved": "2026-11-13"}
    conflicts = fo_history.apply_circulars(rows, [
        {"symbol": "OLDCO", "instrument": "FUTSTK", "action": "EXCLUDE", "announced": "2017-03-10", "effective_to": "2017-03-30", **cite},
        {"symbol": "NEWCO", "action": "INCLUDE", "announced": "2024-07-01", "effective_from": "2024-07-05"},   # no source
        {"symbol": "KEEP", "action": "EXCLUDE", "announced": "2017-03-10", "effective_to": "2017-03-20", **cite}])
    old = next(r for r in rows if r["symbol"] == "OLDCO" and r["instrument"] == "FUTSTK")
    assert old["effective_to"] == "2017-03-30" and old["to_bracket"] is None and old["announced"] == "2017-03-10"
    assert old["source"]["confirmed_by"][0]["url"] == cite["url"]
    assert [c["symbol"] for c in conflicts] == ["NEWCO", "KEEP"]
    assert "D-004" in conflicts[0]["conflict"]


def test_the_shipped_list_carries_the_history_and_the_cited_exclusion():
    fo_list = data.fo_monthly_list({"file": "data/fo_list_monthly.json"})
    h = fo_list.history
    assert h is not None and h.coverage[fo_history.BHAVCOPY]["first"] == "2016-06-01"   # T-3562: daily files from June 2016
    cyient = next(r for r in h.rows if r["symbol"] == "CYIENT" and r["instrument"] == "FUTSTK")
    assert cyient["reason"]["out"] == "EXCLUDED" and cyient["last_tradable_expiry"] == "2025-12-30"
    assert "FAOP70954" in cyient["source"]["confirmed_by"][0]["url"]
    assert "CYIENT" in h.members_on(date(2025, 12, 15)) and "CYIENT" not in h.members_on(date(2026, 1, 1))


def test_continuous_rows_are_survivors_only_and_bracket_the_membership_end():
    rows = fo_history.from_continuous("BACKCO", [(date(2018, 1, 1), date(2019, 6, 27)), (date(2021, 1, 1), date(2026, 11, 12))],
                                      entry_seen=False, windup_days=92)
    h = fo_history.History(fo_history.merge(None, rows, (date(2018, 1, 1), date(2025, 9, 30))))
    assert h.covered(date(2020, 1, 1)) == fo_history.CONTINUOUS
    assert "BACKCO" in h.members_on(date(2019, 6, 27)) and "BACKCO" not in h.members_on(date(2020, 1, 1))   # the F&O hole
    assert "BACKCO" in h.uncertain_on(date(2019, 6, 1), fo_history.MEMBER)
    assert rows[0]["reason"]["in"] == "IN_STORE_AT_START" and rows[1]["reason"]["in"] == "RE_ENTERED"


# ------------------------------------------------------------------------------------------------- the research rules

def _data(tmp_path: Path, built: Path | None, on: bool) -> rr.Data:
    for name in ("KEEP", "NEWCO", "OLDCO"):
        (tmp_path / "backtest" / "5minute" / name).mkdir(parents=True, exist_ok=True)
    cache = SimpleNamespace(contracts=lambda as_of=None: {"KEEP": [], "NEWCO": [], "NIFTY": []})
    spec = {"research_rules": on, "monthly_list": {"file": str(built or tmp_path / "missing.json"), "until": "2026-10-13"}}
    config = {"engine": {"modelled": {"fo_membership": spec}}}
    windows = {"development": ["2017-03-01", "2017-03-02", "2017-03-15", "2017-03-31"], "holdout_from": "2026-01-01"}
    d = rr.Data(cache, windows, None, tmp_path, config)
    d.use_fo_membership()
    return d


def _events(symbol: str, *days: str) -> list[dict]:
    return [{"signal_day": d, "symbol": symbol} for d in days]


def test_the_research_universe_in_2017_is_point_in_time(tmp_path, built):
    """Old: FNO_STOCKS was today's list (KEEP, NEWCO) on every 2017 day; OLDCO's 2017 signals never existed."""
    off = _data(tmp_path, built, on=False)
    assert off.symbols("FNO_STOCKS") == ["KEEP", "NEWCO"]                # the switch off keeps the old universe, labelled
    on = _data(tmp_path, built, on=True)
    assert on.symbols("FNO_STOCKS") == ["KEEP", "NEWCO", "OLDCO"]
    assert on.keep_members("NEWCO", _events("NEWCO", "2017-03-01")) == []
    assert on.keep_members("OLDCO", _events("OLDCO", "2017-03-01", "2017-04-20")) == _events("OLDCO", "2017-03-01", "2017-04-20")
    assert on.keep_members("OLDCO", _events("OLDCO", "2017-06-01")) == []
    assert on.keep_members("KEEP", _events("KEEP", "2016-12-30")) == []  # before the first file: dropped, counted
    assert on.keep_members("KEEP", _events("KEEP", "2026-11-12")) == _events("KEEP", "2026-11-12")   # after the files: today's list
    basis = on.fo_basis()
    assert basis["basis"] == "POINT_IN_TIME_FO_MEMBERSHIP"
    # OLDCO 1 Jun 2017: June has no file, so UNKNOWN (T-3524), dropped all the same
    assert basis["events"] == {"not_member": 1, "no_file_month": 1, "member": 2, "before_first_file": 1, "after_files_todays_list": 1}


def test_t3500_a_stock_that_left_in_month_m_is_excluded_after_m_and_the_off_switch_is_labelled(tmp_path, built):
    """T-3500: OLDCO left F&O in March 2017 (no new far month after the March expiry): its March signals are kept, its later
    ones are not. The shipped switch stays off while the history covers only Oct 2025 onward, and the night says so."""
    on = _data(tmp_path, built, on=True)
    assert on.keep_members("OLDCO", _events("OLDCO", "2017-03-01")) == _events("OLDCO", "2017-03-01")
    assert on.keep_members("OLDCO", _events("OLDCO", "2017-06-01", "2017-07-03")) == []
    from backtest.core import load_config
    from backtest.core.engine import modelled_settings
    spec = modelled_settings(load_config()).get("fo_membership") or {}
    shipped = data.fo_monthly_list(spec.get("monthly_list")).history
    if spec.get("research_rules") is not True:      # off: only because the dated history does not reach the development span
        months = fo_history.month_summary(shipped.months)   # T-3524: from June 2016, the research development start
        assert months["from"] == "2016-06" and months["known_without_break_from"] > months["from"]


def test_switched_on_without_a_history_a_stock_rule_fails_closed(tmp_path):
    on = _data(tmp_path, None, on=True)
    with pytest.raises(rr.FoMembershipMissing):
        on.symbols("FNO_STOCKS")
    assert on.symbols("NIFTY") == ["NIFTY 50"]                           # index rules are not affected


def test_the_development_cache_key_changes_with_the_switch(tmp_path, built):
    row = {"name": "X"}
    assert rr._dev_key(row, "v1", _data(tmp_path, built, False)) != rr._dev_key(row, "v1", _data(tmp_path, built, True))

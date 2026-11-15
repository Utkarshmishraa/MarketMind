"""T-3562 (owner go-ahead 15 Nov 2026): the 14 F&O rename candidates confirmed from NSE's circulars (D-004) and the
F&O membership history extended to June 2016 (the research development start) from NSE's daily F&O bhavcopies.

Before: the 14 pairs were UNCONFIRMED candidates, so a renamed stock's history was cut in two (the old name "left" F&O,
the new one "joined" the next day) and research_rules dropped every signal day of June 2016 - Dec 2017 as UNKNOWN (no
file). Fixture files (legacy layout) with an injected calendar for the build; the committed list file for the coverage.
Fails on the old code: no such RENAMES rows, the committed history's 2016-17 months UNKNOWN and the 14 still candidates.
"""
from __future__ import annotations

import json
from datetime import date

import pytest

from backtest.core import data, fo_history
from backtest.tests.test_t3448_fo_membership_history import _legacy
from backtest.tools import fo_monthly_list as tool

CONFIRMED = {"CADILAHC": "ZYDUSLIFE", "GMRINFRA": "GMRAIRPORT", "IDFCBANK": "IDFCFIRSTB", "INFRATEL": "INDUSTOWER",
             "KPIT": "BSOFT", "L&TFH": "LTF", "LTI": "LTM", "MCDOWELL-N": "UNITDSPR", "MOTHERSUMI": "MOTHERSON",
             "NIITTECH": "COFORGE", "PVR": "PVRINOX", "SRTRANSFIN": "SHRIRAMFIN", "TATAGLOBAL": "TATACONSUM",
             "ZOMATO": "ETERNAL"}
COMMITTED = tool.DEFAULT_OUT


def test_each_rename_is_read_in_its_nse_circular():
    rows = {r["old"]: r for r in tool.RENAMES}
    for old, new in CONFIRMED.items():
        row = rows[old]
        assert row["new"] == new
        date.fromisoformat(row["from"])                                    # the circular's effective date
        src = row["source"]
        assert src["url"].startswith("https://archives.nseindia.com/content/circulars/")   # NSE's own archive
        assert old in src["title"] and src["retrieved"] == "2026-11-15"
    assert len({r["old"] for r in tool.RENAMES}) == len(tool.RENAMES)       # one row per old symbol


@pytest.fixture
def renamed_build(tmp_path, monkeypatch):
    """ZOMATO on 8 Apr 2025, ETERNAL from 9 Apr (NCL/CMPT/67495): one stock, never a leaver plus a joiner."""
    folder = tmp_path / "fo"
    folder.mkdir()
    exp = ["24-Apr-2025", "29-May-2025", "26-Jun-2025"]
    _legacy(folder, "2025-04-08", {"KEEP": exp, "ZOMATO": exp})
    _legacy(folder, "2025-04-09", {"KEEP": exp, "ETERNAL": exp})
    out = tmp_path / "fo_list_monthly.json"
    monkeypatch.setattr(tool, "_sessions", lambda first, last: {date(2025, 4, 8), date(2025, 4, 9)})
    assert tool.main(["--dir", str(folder), "--out", str(out), "--months-from", "2025-04"]) == 0
    monkeypatch.setattr(data, "_FO_LISTS", {})
    return json.loads(out.read_text(encoding="utf-8"))


def test_a_confirmed_rename_keeps_one_history_under_todays_name(renamed_build):
    history = renamed_build["history"]
    assert history["rename_candidates"] == []
    h = fo_history.History(history)
    assert "ETERNAL" in h.members_on(date(2025, 4, 8)) and "ZOMATO" not in h.members_on(date(2025, 4, 8))
    assert {r["symbol"] for r in history["rows"]} == {"KEEP", "ETERNAL"}
    assert renamed_build["lists"]["2025-04-08"] == ["KEEP", "ZOMATO"]       # the list keeps the name NSE printed


def test_the_committed_history_covers_the_development_start_and_has_no_open_candidate():
    payload = json.loads(COMMITTED.read_text(encoding="utf-8"))
    months = payload["history"]["months"]
    early = {m: v for m, v in months.items() if "2016-06" <= m <= "2017-12"}
    assert len(early) == 19 and all(v["status"] != fo_history.UNKNOWN and v["files"] > 0 for v in early.values())
    first = (payload["history"]["coverage"].get(fo_history.BHAVCOPY) or {}).get("first")
    assert first == "2016-06-01"
    open_pairs = {c["old"] for c in payload["history"]["rename_candidates"]}
    assert not open_pairs & set(CONFIRMED)
    assert {r["old"] for r in payload["renames"]} >= set(CONFIRMED)

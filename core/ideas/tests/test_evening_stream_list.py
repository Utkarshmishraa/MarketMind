"""Owner, 7 Nov 2026: the evening stream list. Tonight's scan and open stock ideas, without F&O stocks, each with why it is on
the list; written only from the session's own scan; shown on Tomorrow's watchlist. SIMULATED rows, fixed clocks."""
from __future__ import annotations

from datetime import date, datetime, timedelta

import pytest

from ideas import evening_stream_list as esl, tomorrow_watchlist as tw, tomorrow_watchlist_read as twr
from ideas.clock import IST
from shared.contracts.ideas_params import load_params
from shared.contracts.bar import Bar
from shared.contracts import evening_stream_list as contract

SESSION = date(2026, 11, 6)
TARGET = date(2026, 11, 8)
NOW = datetime(2026, 11, 6, 16, 30, tzinfo=IST)
SCAN = {"as_of": SESSION.isoformat(), "scan_id": "s1", "watchlist": ["B1", "FNO1", "B2", "S1", "FNO2", "S2", "S3"],
        "all_candidates": {"buy": 3, "sell": 4}}


def test_open_ideas_first_then_each_side_in_turn_and_no_fno_stock_ever():
    names = esl.ordered_names(SCAN, {"OPEN1", "S2", "FNO1"}, {"FNO1", "FNO2"})
    assert names == ["OPEN1", "S2", "B1", "S1", "B2", "S3"]    # S2 only once; a held F&O stock is on the stream anyway


def test_every_name_says_why_and_an_open_idea_says_so():
    body = esl.build(SCAN, {"OPEN1"}, {"FNO1", "FNO2"}, lambda s: [], load_params(), NOW, TARGET)
    assert body["target_session"] == "2026-11-08" and body["built_from"] == "2026-11-06"
    assert body["count"] == len(body["names"]) == 6
    rows = {r["symbol"]: r["why"] for r in body["names"]}
    assert rows["OPEN1"] == esl.OPEN_IDEA_WORDS and rows["B1"] == esl.SCAN_WORDS


def _rising(n=260):
    """An uptrend with pullbacks, ending just under its high, so the RSI stays inside the breakout rule."""
    first = datetime(2026, 11, 6, tzinfo=IST) - timedelta(days=n - 1)
    bars = []
    close = 100.0
    for i in range(n):
        close += 1.5 if i % 3 else -1.6
        bars.append(Bar(first + timedelta(days=i), close, close + 0.5, close - 0.5, close, 5_000_000.0))
    return bars


def test_the_why_comes_from_the_setup_the_scan_rule_finds_in_plain_figures():
    row = esl.setup_row("B1", _rising(), load_params())
    assert row["side"] == "BUY" and row["family"] == "BREAKOUT" and row["trigger"] > 0
    assert "from its upside level" in row["why"] and "volume" in row["why"]


class _Store:
    def __init__(self, scan):
        self.scan = scan

    def __call__(self, db, mode):
        return self

    def latest_scan(self):
        return self.scan

    def ideas(self, *a):
        return [{"symbol": "OPEN1", "kind": "EQUITY"}, {"symbol": "FNO1", "kind": "OPTION"}]

    def daily_bars(self, symbol):
        return []


@pytest.fixture
def job(tmp_path, monkeypatch):
    db = tmp_path / "t.sqlite3"
    db.write_bytes(b"")
    monkeypatch.setenv("MIA_BACKTEST_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(tw, "fno_names", lambda: {"FNO1", "FNO2"})
    monkeypatch.setattr("ideas.paper_ledger.report_job", lambda *a, **k: None)
    monkeypatch.setattr(esl.clk, "now", lambda: NOW)

    def run(scan):
        monkeypatch.setattr("ideas.ideas.store.IdeaStore", _Store(scan))
        return esl.main(["night", "--session", SESSION.isoformat(), "--db", str(db)])
    return run, tmp_path / "data"


def test_the_job_writes_the_list_for_the_next_session_from_that_sessions_scan(job):
    run, data = job
    assert run(SCAN) == 0
    assert contract.names_for(data, TARGET)[0] == ["OPEN1", "B1", "S1", "B2", "S2", "S3"]


@pytest.mark.parametrize("scan", [None, {**SCAN, "as_of": "2026-11-05"}])
def test_without_that_sessions_scan_the_job_retries_and_writes_nothing(job, scan):
    run, data = job
    assert run(scan) == 1
    assert contract.read(data) is None


def test_the_job_retries_when_the_fno_list_cannot_be_read(job, monkeypatch):
    run, data = job
    monkeypatch.setattr(tw, "fno_names", lambda: None)
    assert run(SCAN) == 1 and contract.read(data) is None


def test_a_list_for_another_day_or_a_broken_one_is_never_used(tmp_path):
    contract.write(tmp_path, {"target_session": "2026-11-08", "names": [{"symbol": "A"}]})
    assert contract.names_for(tmp_path, date(2026, 11, 8)) == (["A"], "")
    assert contract.names_for(tmp_path, date(2026, 11, 9))[0] == []
    (tmp_path / contract.RELATIVE_PATH).write_text('{"schema": "other", "names": []}', encoding="utf-8")
    assert contract.names_for(tmp_path, date(2026, 11, 8))[1].startswith("unreadable")


def _row():
    return {"body": {"target_session": "2026-11-08", "built_from": "2026-11-06", "picks": []}, "fired": None}


def test_tomorrows_watchlist_shows_the_names_before_the_open_only():
    rows = {"row": _row(), "previous": None, "recent": [], "bars": {},
            "stream_list": {"target_session": "2026-11-08", "built_from": "2026-11-06",
                            "names": [{"symbol": "RAIN", "why": "0.9% from its upside level 239.10", "side": "BUY"}]}}
    before = twr.view_of(rows, None, NOW)["stream_list"]
    assert before["state"] == "READY" and before["count"] == 1
    assert before["names"] == [{"symbol": "RAIN", "why": "0.9% from its upside level 239.10"}]
    after = twr.view_of(rows, None, datetime(2026, 11, 8, 16, 0, tzinfo=IST))["stream_list"]
    assert after["count"] == 1 and after["names"] == []


@pytest.mark.parametrize("stored", [None, {"error": "ValueError"}, {"target_session": "2026-11-05", "names": [{"symbol": "OLD"}]}])
def test_no_list_for_that_session_is_said_never_shown_as_tomorrows(stored):
    rows = {"row": _row(), "previous": None, "recent": [], "bars": {}, "stream_list": stored}
    out = twr.view_of(rows, None, NOW)["stream_list"]
    assert out["state"] == "NONE" and out["names"] == [] and "not written" in out["text"]

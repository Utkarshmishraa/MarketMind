"""T-3975 / owner 19 Nov 2026: the DAY TABLE: every idea the system raised in a session, alerted or not, with what happened to it
afterwards and a plain verdict; summary strip; filters; CSV; stored per session for the research code; owner only. Built over the
T-1594 Day review fixture (SIMULATED ideas: one approved that reached target 1, one held back by the backtest and stopped, one
that expired with a time exit, one with a thin quote, one watch only) plus fake options-lane decisions. No network, no Kite, no
orders. Fails on the old code: there was no table, no route, no CSV and no stored day."""
from __future__ import annotations

import csv
import io
from datetime import timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from ideas import day_review as dr, day_table as dt, paper_ledger as pl
from ideas.alerts import service as _service  # noqa: F401
from ideas.ask_contract import OWNER_READ_HEADER
from ideas.day_review_router import build_router
from ideas.tests.test_t1594_day_review import AFTER_CLOSE, DAY, _gate_advisory, session, stores  # noqa: F401
from option_charges import load_costs

LANE = [{"trigger_id": "t-missed", "state": "MISSED", "failed_check": None, "symbol": "FINNIFTY", "side": "CE", "tradingsymbol": None,
         "bar_close_at": "2026-10-06T10:00:00+05:30", "words": "Missed: seen 5 min after the 10:00 candle", "family": "INTRADAY_BREAKOUT",
         "source": "index", "idea_id": None},
        {"trigger_id": "t-thin", "state": "REFUSED", "failed_check": "spread", "symbol": "BANKEX", "side": "PE", "tradingsymbol": None,
         "bar_close_at": "2026-10-06T11:15:00+05:30", "words": "Not alerted: spread 2.4% (max 1%)", "family": "INTRADAY_BREAKDOWN",
         "source": "index", "idea_id": None},
        {"trigger_id": "t-card", "state": "ALERTED", "failed_check": None, "symbol": "X", "side": "CE", "tradingsymbol": "X26OCT105CE",
         "bar_close_at": "2026-10-06T10:20:00+05:30", "words": "Alert sent", "family": "STAGED_BREAKOUT", "source": "watchlist",
         "idea_id": "WIN"}]


@pytest.fixture
def day(tmp_path):
    s = session(tmp_path)
    ledger, marks = stores(tmp_path)
    pl.run(s, ledger, DAY, load_costs(), tape_roots=[])
    dr.invalidate()
    view = dr.view(s, ledger, marks, DAY, costs_cfg=load_costs(), now=AFTER_CLOSE)
    return s, ledger, marks, view, dt.build(DAY.isoformat(), view["cards"], LANE)


def by_name(table):
    return {r["row_key"]: r for r in table["rows"]}


def test_every_idea_is_a_row_with_its_verdict_and_the_lane_decisions_that_never_became_ideas(day):
    _s, _l, _m, _v, table = day
    rows = by_name(table)
    assert {k for k in rows if k.startswith("idea:")} == {"idea:WIN", "idea:HELD", "idea:LAPSE", "idea:THIN", "idea:NOENT"}
    assert {k for k in rows if k.startswith("lane:")} == {"lane:t-missed", "lane:t-thin"}        # t-card is the WIN row, never twice
    assert {k: r["verdict"] for k, r in rows.items()} == {
        "idea:WIN": "WORKED", "idea:HELD": "NOT_OFFERED", "idea:LAPSE": "FAILED", "idea:THIN": "NOT_TRADABLE",
        "idea:NOENT": "NOT_OFFERED", "lane:t-missed": "NOT_OFFERED", "lane:t-thin": "NOT_TRADABLE"}
    assert table["columns"] == list(dt.COLUMNS) and all(list(r) == list(dt.COLUMNS) for r in table["rows"])
    assert all(r["label"].startswith("PAPER / SIMULATED") for r in table["rows"])


def test_a_row_says_what_the_idea_did_and_when_with_the_stop_in_force_and_the_result_after_costs(day):
    _s, _l, _m, _v, table = day
    win, lapse, noent = (by_name(table)[k] for k in ("idea:WIN", "idea:LAPSE", "idea:NOENT"))
    assert win["name"] and win["rule"] and win["kind"] in ("Stock option", "Index option") and win["alerted"] is True
    assert win["entry"] is not None and win["stop_in_force"] is not None and win["target_1"] is not None
    # it reached target 1 and is still open in the ledger (ACTIVE): the verdict is Worked, the result is not decided and says so
    assert win["target_1_at"] == "2026-10-06T10:30:00+05:30" and win["stop_at"] is None and win["verdict_words"] == "Worked"
    assert win["result_rupees_1_lot"] is None and win["result_basis"] is None and win["signal_at"] == "2026-10-06T10:00:00+05:30"
    assert win["alert_at"] and win["alert_lag_seconds"] is not None
    assert lapse["verdict"] == "FAILED" and lapse["result_rupees_1_lot"] < 0 and lapse["exit_at"]
    assert noent["alerted"] is False and noent["result_rupees_1_lot"] is None and noent["exit_reason"] == "entry price never reached"
    held = by_name(table)["idea:HELD"]
    assert held["alerted"] is False and held["stop_at"] and held["reason"].startswith("Watch only: backtest says this loses")


def test_the_summary_counts_alerted_worked_failed_and_the_average_over_the_priced_ones(day):
    _s, _l, _m, _v, table = day
    s = table["summary"]
    assert s["ideas"] == 7 and s["alerted"] == 2                                              # WIN approved, LAPSE expired undecided
    assert s["decided"] == 2 and s["worked_pct"] == 50.0 and s["failed_pct"] == 50.0
    lapse = by_name(table)["idea:LAPSE"]["result_rupees_1_lot"]
    assert s["priced"] == 1 and s["average_result_rupees_1_lot"] == pytest.approx(lapse, abs=0.01)   # WIN's result is not decided yet
    assert s["by_verdict"]["NOT_TRADABLE"] == 2 and s["by_verdict"]["WORKED"] == 1
    assert set(s["by_kind"]) >= {"Index option"} and s["by_rule"]


def test_filters_cut_the_rows_and_the_summary_and_csv_is_the_same_table(day):
    _s, _l, _m, _v, table = day
    cut = dt.filtered(table, verdict="NOT_TRADABLE")
    assert {r["row_key"] for r in cut["rows"]} == {"idea:THIN", "lane:t-thin"} and cut["summary"]["ideas"] == 2
    assert cut["filter"] == {"kind": None, "rule": None, "verdict": "NOT_TRADABLE"}
    parsed = list(csv.reader(io.StringIO(dt.csv_text(table))))
    assert parsed[0] == list(dt.COLUMNS) and len(parsed) == 1 + len(table["rows"])
    first = dict(zip(parsed[0], parsed[1]))
    assert first["row_key"] == table["rows"][0]["row_key"] and first["session"] == DAY.isoformat()


def test_verdict_rules_cover_every_outcome():
    v = dt.verdict_of
    assert v(group="target", state="approved", net=10.0, entered=True) == "WORKED"
    assert v(group="stop", state="approved", net=-5.0, entered=True) == "STOPPED_OUT"
    assert v(group="other_exit", state="pending", net=-1.0, entered=True) == "FAILED"
    assert v(group="other_exit", state="pending", net=2.0, entered=True) == "EXPIRED"
    assert v(group="not_triggered", state="expired", net=None, entered=False) == "EXPIRED"
    assert v(group="open", state="pending", net=None, entered=True) == "UNDECIDED"
    assert v(group="target", state="take_with_care", net=9.0, entered=True) == "NOT_TRADABLE"
    assert v(group=None, state=None, net=None, entered=False, failed_check="oi") == "NOT_TRADABLE"
    assert v(group=None, state=None, net=None, entered=False, failed_check="price") == "NOT_OFFERED"


def test_the_route_is_owner_only_serves_json_and_csv_and_stores_a_finished_sessions_table(day, monkeypatch):
    s, ledger, marks, _v, _t = day
    from ideas.ideas.option_lane import record
    monkeypatch.setattr(record, "session_setups", lambda store, session: LANE)
    monkeypatch.setattr(dr, "last_completed", lambda *a, **k: DAY)
    app = FastAPI()
    app.include_router(build_router(s, s.database_path, ledger=ledger, feedback=marks))
    client = TestClient(app)
    params = {"session": DAY.isoformat()}
    assert client.get("/api/ideas/day-review/table", params=params).status_code == 403           # not the owner's browser
    assert client.get("/api/ideas/day-review/table.csv", params=params).status_code == 403
    owner = {OWNER_READ_HEADER: "1"}
    got = client.get("/api/ideas/day-review/table", params=params, headers=owner)
    assert got.status_code == 200
    body = got.json()
    assert body["schema"] == dt.SCHEMA and body["session"] == DAY.isoformat() and len(body["rows"]) == 7
    assert body["summary"]["alerted"] == 2 and "previous_session" in body
    cut = client.get("/api/ideas/day-review/table", params={**params, "verdict": "WORKED"}, headers=owner).json()
    assert [r["row_key"] for r in cut["rows"]] == ["idea:WIN"] and cut["summary"]["ideas"] == 1
    csv_got = client.get("/api/ideas/day-review/table.csv", params={**params, "verdict": "WORKED"}, headers=owner)
    assert csv_got.status_code == 200 and csv_got.headers["content-type"].startswith("text/csv")
    assert f'day-ideas-{DAY.isoformat()}.csv' in csv_got.headers["content-disposition"]
    assert len(list(csv.reader(io.StringIO(csv_got.text)))) == 2
    assert marks.kept_table(DAY.isoformat()) is not None or body["period_state"] != "HISTORY"   # a finished session is kept


def test_a_card_that_lapsed_before_the_owner_chose_is_said_once_and_counts_as_it_did(tmp_path):
    """T-4272 (live review 20 Nov 2026): the state said 'Expired before you decided' and the verdict chip 'Not decided yet'."""
    card = {"idea_id": "L", "symbol": "ITC", "contract": None, "side": "BUY", "family": "BREAKOUT", "kind": "STOCK",
            "time": "2026-11-19T09:30:00+05:30", "shown_at": "2026-11-19T09:31:00+05:30", "state": "expired",
            "state_words": "Expired before you decided", "levels": {"entry": 100.0, "stop": 90.0, "targets": [110.0]}, "gates": [],
            "stages": [], "stop_pair": {}, "outcome": {"code": "OPEN", "group": "open"}, "own_trade": {}, "feedback": None}
    row = dt.card_row("2026-11-19", card)
    assert row["verdict"] == "UNDECIDED" and row["verdict_words"] == "Expired, no decision"   # old: 'Not decided yet'
    pending = dt.card_row("2026-11-19", {**card, "state": "pending", "state_words": "Not decided"})
    assert pending["verdict_words"] == "Not decided yet"
    assert dt.summary([row])["by_verdict"] == {"UNDECIDED": 1} and dt.summary([row])["decided"] == 0


def test_a_stored_table_reads_back_for_the_research_code_and_a_missing_one_is_none(tmp_path):
    marks = dr.FeedbackStore(tmp_path / "i-day-review.sqlite3")
    assert marks.kept_table("2026-10-06") is None
    table = dt.build("2026-10-06", [], LANE[:2])
    marks.keep_table("2026-10-06", table)
    assert marks.kept_table("2026-10-06")["rows"] == table["rows"] and marks.kept_table("2026-10-06")["schema"] == dt.SCHEMA
    (marks.table_dir / "2026-10-07.json").write_text("{not json", encoding="utf-8")
    assert marks.kept_table("2026-10-07") is None


def test_best_and_worst_price_after_the_alert_come_from_the_recorded_excursions_and_a_short_goes_the_other_way():
    base = {"idea_id": "Z", "symbol": "NIFTY", "contract": "NIFTY26DEC25000CE", "side": "BUY", "family": "BREAKOUT", "kind": "OPTION",
            "option_type": "CE", "time": "2026-11-19T10:00:00+05:30", "shown_at": "2026-11-19T10:00:42+05:30", "state": "pending",
            "state_words": "Not decided", "levels": {"entry": 100.0, "stop": 90.0, "targets": [110.0]}, "gates": [], "stages": [
                {"type": "ACTIVATED", "at": "2026-11-19T10:01:00+05:30", "price": 100.0},
                {"type": "STOP_HIT", "at": "2026-11-19T10:40:00+05:30", "price": 90.0}],
            "stop_pair": {"stop_now": 90.0, "stop_initial": 90.0, "stop_trailed": False, "stop_moved_at": None, "ended_at": None},
            "outcome": {"code": "STOP_FIRST", "group": "stop", "entry": 100.0, "net_rupees_1_lot": -950.0, "basis": "PAPER_LEDGER",
                        "max_favourable_points": 4.0, "max_adverse_points": 11.0, "exit_at": "2026-11-19T10:40:00+05:30",
                        "exit_reason": "stop reached"}, "own_trade": {"taken": True, "words": "you took this trade"}, "feedback": None}
    row = dt.card_row("2026-11-19", base)
    assert (row["best_price"], row["worst_price"]) == (104.0, 89.0) and row["verdict"] == "STOPPED_OUT"
    assert row["alert_lag_seconds"] == 42.0 and row["stop_at"] == "2026-11-19T10:40:00+05:30"
    assert row["taken"] is True and row["your_trade"] == "you took this trade" and row["result_basis"] == "paper ledger, after costs"
    short = dt.card_row("2026-11-19", {**base, "side": "SELL"})
    assert (short["best_price"], short["worst_price"]) == (96.0, 111.0)                      # a sold option gains as the price falls


def test_the_after_close_step_stores_the_finished_sessions_table_without_the_page_and_not_before_the_close(day, monkeypatch):
    """Owner 19 Nov 2026 (Trades day review): the table was stored only when the page read it. The nightly paper_ledger step stores it."""
    from ideas.ideas.option_lane import record
    from ideas.tests.test_t1594_day_review import ist
    s, ledger, marks, _v, _t = day
    monkeypatch.setattr(record, "session_setups", lambda store, session: LANE)
    assert marks.kept_table(DAY.isoformat()) is None                                              # nobody opened the page
    dr.invalidate()
    early = dt.keep_after_close(s, ledger, marks, DAY, costs_cfg=load_costs(), now=ist(DAY, "14:00"))
    assert early["kept"] is False and marks.kept_table(DAY.isoformat()) is None                  # the day is not finished before the close
    dr.invalidate()
    got = dt.keep_after_close(s, ledger, marks, DAY, costs_cfg=load_costs(), now=AFTER_CLOSE)
    assert got == {"kept": True, "rows": 7, "reason": None}
    kept = marks.kept_table(DAY.isoformat())
    assert kept["schema"] == dt.SCHEMA and len(kept["rows"]) == 7 and {r["row_key"] for r in kept["rows"]} >= {"idea:WIN", "lane:t-missed"}


def test_the_job_line_says_when_the_day_table_was_kept_or_failed(day, monkeypatch, tmp_path):
    s, ledger, marks, _v, _t = day
    mine = {}
    monkeypatch.setattr(dt, "keep_after_close", lambda *a, **k: (_ for _ in ()).throw(OSError("disk")))
    pl._keep_day_table(s, ledger, s.database_path, DAY, load_costs(), mine)
    assert mine["day_table"] == {"kept": False, "error": "OSError"}                              # stated, never hidden; the ledger is already stored
    assert pl.day_table_words(mine["day_table"]) == "; day table FAILED (OSError)"
    assert pl.day_table_words({"kept": True, "rows": 7}) == "; day table kept (7 rows)"
    assert pl.day_table_words({"kept": False, "reason": "the session is not finished"}) == "; day table not kept (the session is not finished)"
    assert pl.day_table_words(None) == ""

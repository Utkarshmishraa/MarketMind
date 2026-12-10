"""T-4164 / T-3962 / T-3807 / T-3809 (live 19 Nov 2026, System page check): the server's words on System / Settings / Logs
disagreed with each other. Each test fails on the old code. Fixed clocks, temporary stores, no network."""
from __future__ import annotations

import json
from datetime import datetime, timezone

import shared.session
from ideas import operations_logs, ops_board, reliability_day as rd, storage_view as sv
from ideas.system_view import strategies as st
from ideas.tests.test_t2443_reliability_day import DAY, NOW, ist, ops_store
from ideas.tests.test_t3475_collector_rest import MON_AFTER_START, MON_BEFORE_START, RESTED, watchdog
from shared import collector_state

IST = shared.session.IST
JOBS_NOW = datetime(2026, 11, 19, 6, 0, tzinfo=timezone.utc)


# ── jobs: one count ──────────────────────────────────────────────────────────────────────────────────────────────
def _rows(n=61, summary="SUCCESS"):
    rows = [{"job": f"job{i}", "session": "2026-11-18", "status": "SUCCESS"} for i in range(n)]
    return [*rows, {"job": "chain_summary", "session": "2026-11-18", "status": summary}]


def test_the_chain_summary_row_is_not_counted_as_a_job_so_the_card_says_61_of_61():
    card = ops_board.jobs_view(_rows(), JOBS_NOW, None, trading_day=False)
    assert (card["done"], card["total"]) == (61, 61)                 # old: 62 of 62 beside the chain's own 61 of 61
    assert card["message"].startswith("61 of 61 jobs done")


def test_a_failed_chain_summary_stays_counted_and_named():
    card = ops_board.jobs_view(_rows(summary="FAILED"), JOBS_NOW, None, trading_day=False)
    assert card["total"] == 62 and card["failed"] == 1 and "chain_summary" in card["message"]


# ── the collector the morning start started is not 'still resting' ───────────────────────────────────────────────
def test_a_collector_started_again_is_not_resting_and_one_not_started_still_is(tmp_path):
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    rested = watchdog(tmp_path / "a", RESTED)
    assert collector_state.night_rest(MON_BEFORE_START, state_dir=rested)["collector"] is True
    started = watchdog(tmp_path / "b", RESTED, start={"day": "2026-11-02", "attempts": [1.0]})
    assert collector_state.night_rest(MON_AFTER_START, state_dir=started)["collector"] is False   # old: True
    card = {"id": "collector", "health": "UNAVAILABLE"}
    ops_board.apply_rest([card], collector_state.night_rest(MON_AFTER_START, state_dir=started))
    assert "resting" not in card
    ops_board.apply_rest([card], collector_state.night_rest(MON_BEFORE_START, state_dir=rested))
    assert card["resting"] is True


# ── restart counts: one unit ─────────────────────────────────────────────────────────────────────────────────────
def test_the_restart_figure_counts_service_restarts_like_the_unplanned_split(tmp_path):
    # two services restart in the same probe minute: one probe event, two service restarts
    reports = [(ist(10, m), ((100.0 + m, 100.0 + m) if m < 5 else (1.0 + m, 1.0 + m))) for m in range(0, 11)]
    store = ops_store(tmp_path, reports, [])
    lo, _hi = rd.day_bounds(DAY)
    with store.connect() as conn:
        out, _stack = rd.restart_latency(conn, lo, NOW.astimezone(timezone.utc), {})
    assert sum(s["restarts"] for s in out["services"]) == 2
    assert out["restarts"] == 2                                      # old: 1 (the events), under '2 unplanned'
    split = rd.split_restarts(out, {"stack": 0, "service_deploys": {}, "rollbacks": 0})
    assert split["unplanned"] <= out["restarts"]


# ── Settings words off-session ───────────────────────────────────────────────────────────────────────────────────
ENGINE = {"market_data_state": "MARKET_DATA_LIVE", "status": "OK", "last_tick_age_s": 0.0,
          "raw_capture": {"updates": {"last_update_age_s": 0.0}, "missing_minutes": {"count": 0, "sample": []}},
          "symbols": {"gap_open": 0}}


def test_off_session_data_freshness_says_no_age_and_no_minutes_missing():
    closed = st.freshness_block(ENGINE, None, "closed", None)
    assert "last_update_age_s" not in closed and closed["missing"] is None      # old: 0 s ago, 0 minutes missing
    live = st.freshness_block(ENGINE, None, "session", None)
    assert live["last_update_age_s"] == 0.0 and live["missing"]["count"] == 0


def test_the_lane_verdict_off_session_is_market_closed_not_alerting():
    counts = {"B1": {"alerts": 2, "refusals": 3, "data_refusals": 0}}
    quiet = {"status": "ok", "tone": "info"}
    closed = st.verdict("closed", quiet, quiet, quiet, counts, "2026-11-18", "2026-11-19")
    assert closed["word"] == "Market closed" and "2 alert(s) on 2026-11-18" in closed["text"]   # old: Alerting
    assert st.verdict("session", quiet, quiet, quiet, counts, "2026-11-19", "2026-11-19")["word"] == "Alerting"


# ── storage: a store cleaned once a day is not 'not running' the day after ───────────────────────────────────────
def test_a_store_holds_the_sessions_since_its_clean_up_without_a_warning():
    schedule = shared.session.load()
    raw = {"id": "option-chain", "name": "Option chain snapshots", "state": "ok", "first_day": "2026-11-09",
           "last_day": "2026-11-18", "span_days": 10, "bytes": 1,
           "cleanup": {"at": "2026-11-17T18:29:04+00:00", "state": "ok", "removed": 1, "failed": [], "expected_hours": 48},
           "retention": {"text": "the last 5 trading days", "value": 5, "unit": "trading days", "forever": False}}
    now = datetime(2026, 11, 19, 7, 0, tzinfo=timezone.utc)
    row = sv._store_row(raw, [], "2026-11-19", now, schedule, measured=now)
    assert row["sessions_held"] == 7 and row["level"] == "ok", row.get("why")     # old: check, 'may not be running'
    stale = {**raw, "cleanup": {**raw["cleanup"], "at": "2026-11-09T18:29:04+00:00"}, "last_day": "2026-11-18"}
    assert sv._store_row(stale, [], "2026-11-19", now, schedule, measured=now)["level"] == "check"


# ── Logs: only an incident handed to a human needs you ───────────────────────────────────────────────────────────
def test_the_logs_count_which_incidents_need_a_human(tmp_path, monkeypatch):
    now = datetime(2026, 11, 19, 7, 0, tzinfo=timezone.utc)
    rows = [{"id": "i1", "at": now.isoformat(), "kind": "incident", "service": "watchdog", "level": "ERROR", "event": "x",
             "message": "a", "data": {"needs_you": False}},
            {"id": "i2", "at": now.isoformat(), "kind": "incident", "service": "watchdog", "level": "CRITICAL", "event": "x",
             "message": "b", "data": {"needs_you": True}}]
    monkeypatch.setattr(operations_logs, "fetch_raw", lambda conn, start, end, limit: [])
    monkeypatch.setattr(operations_logs, "restart_rows", lambda conn, start, end, state_dir: [])
    monkeypatch.setattr(operations_logs, "incident_rows", lambda state_dir, start, end: list(rows))
    monkeypatch.setattr(operations_logs, "deploy_rows", lambda state_dir, start, end: [])

    class Conn:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False
    out = operations_logs.read(lambda: Conn(), tmp_path, now=now)
    assert out["pinned"]["incidents_total"] == 2 and out["pinned"]["incidents_need_you"] == 1
    assert json.dumps(out)    # serialisable


def test_after_the_stock_close_data_freshness_follows_the_segment_still_trading():
    engine = {**ENGINE, "market_data_state": "SESSION_CLOSED", "readiness": {"state": "READY", "in_session": True}}
    live = st.freshness_block(engine, None, "session", None)
    assert (live["word"], live["tone"], live["text"]) == ("Live", "info", "data is live")   # old: act, closed in session
    engine["readiness"]["state"] = "NOT_READY"
    assert st.freshness_block(engine, None, "session", None)["tone"] == "act"


def test_the_data_collection_card_says_the_feed_breaks_and_their_refill():
    from ideas.data_collection import feed_breaks_line
    gaps = {"day": "2026-11-19", "breaks_today": 1, "breaks": [{"from": "13:09:26", "to": "13:10:20"}],
            "minute_refills": {"refilled": 4, "failed": 1}, "symbols_with_a_hole": 2}
    line = feed_breaks_line({"gap_refills": gaps}, "2026-11-19")
    assert line["word"] == "1 today" and line["tone"] == "check"
    assert "from 13:09:26 to 13:10:20" in line["text"] and "4 done, 1 failed" in line["text"]
    quiet = feed_breaks_line({"gap_refills": {"day": "2026-11-19", "breaks_today": 0}}, "2026-11-19")
    assert (quiet["word"], quiet["tone"]) == ("None today", "ok")
    assert feed_breaks_line({"gap_refills": gaps}, "2026-11-20") is None and feed_breaks_line(None, "2026-11-19") is None

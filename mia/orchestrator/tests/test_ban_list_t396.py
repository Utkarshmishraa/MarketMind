"""T-396: the F&O ban list is fetched automatically and the Session page can see it.

- every attempt (timer, nightly, "Retry NSE fetch") is recorded with its error;
- a loaded list keeps its source, the file's own trade date, fetched_at, count and names;
- the state FAILS CLOSED: no list for today on a (possibly) trading day is FAIL, never PASS or N/A;
- "Retry NSE fetch" makes ONE polite request (slot timeout) and is refused when repeated within the gap;
- the paste fallback can ask the server to refuse a list whose trade date is not today.
No network: NSE and the Orchestrator are httpx.MockTransport.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from market_events import cli, sources as src
from orchestrator import api, ban_list as ban_mod
from orchestrator.ban_list import BanListStore
from orchestrator.ban_list_router import build_router
from orchestrator.tests.test_market_events import config as events_config
from orchestrator.tests.test_runtime import make_settings

DAY = date(2026, 10, 8)
AT_0805 = datetime(2026, 10, 8, 2, 35, 10, tzinfo=timezone.utc)   # 08:05:10 IST
CSV_TODAY = "Securities in Ban For Trade Date 08-OCT-2026:\n1,AMBUJACEM\n2,BANDHANBNK\n3,LICHSGFIN\n4,SAIL\n"
CSV_YESTERDAY = "Securities in Ban For Trade Date 07-OCT-2026:\n1,SAIL\n"
URL = "https://nsearchives.nseindia.com/content/fo/fo_secban.csv"


@pytest.fixture()
def store(tmp_path: Path) -> BanListStore:
    s = BanListStore(tmp_path / "orch.sqlite3")
    s.initialize()
    return s


def slot_config(tmp_path):
    cfg = events_config(tmp_path)
    cfg["sources"]["nse_fo_ban"].update({"attempts": 3, "timeout_seconds": 12, "retry_gap_seconds": 25,
                                         "slot_attempts": 1, "slot_timeout_seconds": 10, "retry_min_gap_seconds": 60,
                                         "evening_cutoff_ist": "16:00"})
    return cfg


def nse(handler, clock):
    return src.PoliteHttp({"user_agent": "Mozilla/5.0 test", "min_interval_seconds": 0}, None, 0,
                          transport=httpx.MockTransport(handler), now=clock, sleep=lambda s: None)


# ---------------------------------------------------------------- store
def test_attempts_are_recorded_with_errors_and_lists_keep_provenance(store):
    store.record_attempt(attempted_at=AT_0805, trigger="TIMER", status="FAILED", error="ReadTimeout after 1 attempt(s)",
                         source_url=URL)
    later = AT_0805 + timedelta(minutes=35)
    store.record_attempt(attempted_at=later, trigger="TIMER", status="OK", file_trade_date="2026-10-08",
                         symbols=["sail", "AMBUJACEM"], source_url=URL, fetched_at=later)
    store.set_ban_list(["SAIL", "AMBUJACEM"], as_of=DAY, source="NSE", file_trade_date=DAY, fetched_at=later, source_url=URL)
    rows = store.attempts()
    assert [(r["trigger"], r["status"]) for r in rows] == [("TIMER", "OK"), ("TIMER", "FAILED")]
    assert rows[1]["error"].startswith("ReadTimeout") and rows[0]["names"] == ["SAIL", "AMBUJACEM"] and rows[0]["count"] == 2
    load = store.load_for(DAY)
    assert load["source"] == "NSE" and load["file_trade_date"] == "2026-10-08" and load["count"] == 2
    assert load["names"] == ["AMBUJACEM", "SAIL"] and load["fetched_at"] == later.isoformat() and load["source_url"] == URL
    with pytest.raises(ValueError):
        store.record_attempt(attempted_at=AT_0805, trigger="TELEGRAM", status="OK")
    with pytest.raises(ValueError):
        store.record_attempt(attempted_at=AT_0805, trigger="TIMER", status="MAYBE")


def test_old_ledger_is_migrated_in_place(tmp_path):
    db = tmp_path / "old.sqlite3"
    with sqlite3.connect(db) as conn:   # the T-216 schema, before T-396
        conn.executescript("CREATE TABLE fno_ban_list_loads (as_of_date TEXT PRIMARY KEY, source TEXT NOT NULL, "
                           "symbols INTEGER NOT NULL, loaded_at TEXT NOT NULL);"
                           "INSERT INTO fno_ban_list_loads VALUES ('2026-10-07', 'MANUAL', 0, '2026-10-07T03:00:00+00:00');")
    s = BanListStore(db)
    s.initialize()
    assert s.load_for(date(2026, 10, 7))["file_trade_date"] is None
    assert s.loaded(date(2026, 10, 7))


# ---------------------------------------------------------------- fail-closed state
def test_state_fails_closed(store):
    def state(trading, note=""):
        return ban_mod.ban_state(store, today=DAY, trading_day=trading, calendar_note=note, now=AT_0805)

    store.record_attempt(attempted_at=AT_0805, trigger="TIMER", status="FAILED", error="HTTP 403 after 1 attempt(s)")
    missing = state(True)
    assert missing["check"] == "FAIL" and "no F&O ban list stored for 2026-10-08" in missing["reason"]
    assert missing["attempts"][0]["error"] == "HTTP 403 after 1 attempt(s)" and missing["list"] is None
    unknown = state(None, "not verified for 2026")
    assert unknown["check"] == "FAIL" and "treated as a trading day" in unknown["reason"]   # never N/A on a guess
    assert state(False)["check"] == "N/A"
    # yesterday's file is not today's list
    store.record_attempt(attempted_at=AT_0805 + timedelta(seconds=1), trigger="RETRY", status="OK",
                         file_trade_date="2026-10-07", symbols=["SAIL"])
    store.set_ban_list(["SAIL"], as_of=date(2026, 10, 7), source="NSE", file_trade_date=date(2026, 10, 7))
    stale = state(True)
    # user 9 Oct 2026: yesterday's list is not today's, but the gates use it as the previous trading day's list: WARN
    assert stale["check"] == "WARN" and stale["basis"] == "PREVIOUS_DAY" and stale["list"] is None
    assert stale["reason"] == "previous day's ban list (07 Oct) — today's not loaded yet"
    assert stale["fallback"]["as_of_date"] == "2026-10-07" and stale["fallback"]["list"]["names"] == ["SAIL"]
    store.set_ban_list([], as_of=DAY, source="NSE", file_trade_date=DAY)   # "no securities in ban" is a real list
    ok = state(True)
    assert ok["check"] == "PASS" and ok["list"]["count"] == 0 and ok["list"]["names"] == []


def test_attempt_window_starts_at_the_previous_evening_cutoff(store):
    store.record_attempt(attempted_at=datetime(2026, 10, 7, 4, 0, tzinfo=timezone.utc), trigger="TIMER", status="OK",
                         file_trade_date="2026-10-07", symbols=[])     # 09:30 IST yesterday: yesterday's business
    store.record_attempt(attempted_at=datetime(2026, 10, 7, 12, 0, tzinfo=timezone.utc), trigger="TIMER", status="FAILED",
                         error="ConnectError")                         # 17:30 IST yesterday: for today
    rows = ban_mod.ban_state(store, today=DAY, trading_day=True, now=AT_0805)["attempts"]
    assert [r["error"] for r in rows] == ["ConnectError"]


# ---------------------------------------------------------------- timer slot: one request, attempt recorded
def test_timer_slot_makes_one_request_and_records_the_attempt(tmp_path):
    calls, recorded = [], []

    def down(request):
        calls.append(request)
        raise httpx.ReadTimeout("timed out", request=request)

    def orchestrator(request):
        recorded.append((request.url.path, json.loads(request.content)))
        return httpx.Response(200, json={})

    results = cli.download(slot_config(tmp_path), only=["nse_fo_ban"], http=nse(down, lambda: AT_0805),
                           now=lambda: AT_0805, push_transport=httpx.MockTransport(orchestrator), ban_slot=True,
                           trigger="TIMER")
    assert results["nse_fo_ban"]["status"] == "UNAVAILABLE"
    assert len(calls) == 1 and calls[0].extensions["timeout"]["read"] == 10       # one polite request per slot
    [(path, sent)] = recorded
    assert path == "/api/orchestrator/ban-list/attempts"
    assert sent["trigger"] == "TIMER" and sent["status"] == "FAILED" and "ReadTimeout" in sent["error"]


def test_timer_slot_success_reports_file_date_and_names(tmp_path):
    sent = []

    def orchestrator(request):
        sent.append((request.url.path, json.loads(request.content)))
        return httpx.Response(200, json={})

    cli.download(slot_config(tmp_path), only=["nse_fo_ban"], http=nse(lambda r: httpx.Response(200, text=CSV_TODAY), lambda: AT_0805),
                 now=lambda: AT_0805, push_transport=httpx.MockTransport(orchestrator), ban_slot=True, trigger="TIMER")
    paths = [p for p, _ in sent]
    assert paths == ["/api/orchestrator/ban-list", "/api/orchestrator/ban-list/attempts"]
    attempt = sent[1][1]
    assert attempt["status"] == "OK" and attempt["file_trade_date"] == "2026-10-08"
    assert attempt["symbols"] == ["AMBUJACEM", "BANDHANBNK", "LICHSGFIN", "SAIL"] and attempt["fetched_at"]


# ---------------------------------------------------------------- routes
def app_for(store, tmp_path, handler, clock, trading=(True, "")):
    app = FastAPI()
    app.include_router(build_router(store, events_config=lambda: slot_config(tmp_path), calendar=lambda d: trading,
                                    today=lambda: DAY, now=clock, http=nse(handler, clock)))
    return TestClient(app)


def test_state_route_and_retry_fetch(store, tmp_path):
    clock = {"t": AT_0805}
    now = lambda: clock["t"]   # noqa: E731
    replies = [httpx.ReadTimeout("timed out"), httpx.Response(200, text=CSV_TODAY)]
    calls = []

    def handler(request):
        calls.append(request)
        reply = replies.pop(0)
        if isinstance(reply, Exception):
            raise httpx.ReadTimeout("timed out", request=request)
        return reply

    client = app_for(store, tmp_path, handler, now)
    before = client.get("/api/orchestrator/ban-list/state").json()
    assert before["check"] == "FAIL" and before["retry"]["path"] == "/api/orchestrator/ban-list/fetch"

    failed = client.post("/api/orchestrator/ban-list/fetch").json()
    assert failed["attempt"]["status"] == "FAILED" and "ReadTimeout" in failed["attempt"]["error"]
    assert failed["attempt"]["trigger"] == "RETRY" and failed["state"]["check"] == "FAIL"
    assert len(calls) == 1                                                  # one request, no hidden retries

    too_soon = client.post("/api/orchestrator/ban-list/fetch")
    assert too_soon.status_code == 429 and len(calls) == 1                 # polite: refused, NSE not asked
    assert client.get("/api/orchestrator/ban-list/state").json()["retry"]["wait_seconds"] == 60

    clock["t"] = AT_0805 + timedelta(seconds=61)
    ok = client.post("/api/orchestrator/ban-list/fetch").json()
    assert ok["attempt"]["status"] == "OK" and ok["state"]["check"] == "PASS"
    listed = ok["state"]["list"]
    assert listed["source"] == "NSE" and listed["file_trade_date"] == "2026-10-08" and listed["count"] == 4
    assert listed["names"] == ["AMBUJACEM", "BANDHANBNK", "LICHSGFIN", "SAIL"] and listed["fetched_at"]
    assert [a["status"] for a in ok["state"]["attempts"]] == ["OK", "FAILED"]
    assert store.is_banned("SAIL", DAY)                                     # the idea gates read the same store


def test_t1640_retry_never_writes_the_jobs_event_store(store, tmp_path):
    """T-1640: the event store lives in the jobs-owned volume, mounted read-only in decisions. Before, the Retry path
    wrote <data_dir>/nse_fo_ban.json from the decisions process (a read-only mount turns that into a FAILED retry)."""
    events_dir = Path(slot_config(tmp_path)["data_dir"])
    for body in (CSV_TODAY, None):   # a good file, then a failed fetch: neither writes the store
        handler = (lambda r: httpx.Response(200, text=CSV_TODAY)) if body else (lambda r: httpx.Response(503))
        attempt = ban_mod.fetch_now(store, slot_config(tmp_path), http=nse(handler, lambda: AT_0805), now=lambda: AT_0805)
        assert attempt["status"] == ("OK" if body else "FAILED"), attempt
        assert not events_dir.exists() or not any(events_dir.iterdir()), sorted(events_dir.iterdir())
    assert store.is_banned("SAIL", DAY)   # the decisions copy of the list is still stored


def test_retry_of_yesterdays_file_stays_fail(store, tmp_path):
    client = app_for(store, tmp_path, lambda r: httpx.Response(200, text=CSV_YESTERDAY), lambda: AT_0805)
    body = client.post("/api/orchestrator/ban-list/fetch").json()
    assert body["attempt"]["status"] == "OK" and body["attempt"]["file_trade_date"] == "2026-10-07"
    # user 9 Oct 2026: yesterday's file is stored for its own date and used as the previous day's list (WARN), not today's
    assert body["state"]["check"] == "WARN" and body["state"]["list"] is None
    assert body["state"]["fallback"]["as_of_date"] == "2026-10-07"


def test_attempt_route_accepts_only_job_triggers(store, tmp_path):
    client = app_for(store, tmp_path, lambda r: httpx.Response(500), lambda: AT_0805)
    ok = client.post("/api/orchestrator/ban-list/attempts", json={"attempted_at": AT_0805.isoformat(), "trigger": "TIMER",
                                                                 "status": "FAILED", "error": "HTTP 403"})
    assert ok.status_code == 200 and ok.json()["recorded"]["error"] == "HTTP 403"
    for bad in ({"trigger": "RETRY", "status": "OK"}, {"trigger": "TIMER", "status": "OK", "symbols": ["BAD SYMBOL"]},
                {"trigger": "TIMER", "status": "WHO"}):
        assert client.post("/api/orchestrator/ban-list/attempts", json=bad).status_code == 422


# ---------------------------------------------------------------- the paste fallback and the real app
def test_paste_with_require_today_refuses_another_date(monkeypatch, tmp_path):
    db = tmp_path / "o.sqlite3"
    monkeypatch.setattr(api, "load_settings", lambda: make_settings(db, insight=False))
    monkeypatch.setattr(ban_mod, "ist_today", lambda: DAY)
    with TestClient(api.create_app()) as client:
        wrong = client.post("/api/orchestrator/ban-list", json={"symbols": ["SAIL"], "as_of": "2026-10-07", "source": "MANUAL",
                                                                "header_trade_date": "2026-10-07", "require_today": True})
        assert wrong.status_code == 422 and "not today" in wrong.json()["detail"]
        mismatch = client.post("/api/orchestrator/ban-list", json={"symbols": ["SAIL"], "as_of": "2026-10-08", "source": "MANUAL",
                                                                   "header_trade_date": "2026-10-07"})
        assert mismatch.status_code == 422
        assert client.post("/api/orchestrator/ban-list/fetch", headers={"Origin": "https://evil.example"}).status_code == 403
        ok = client.post("/api/orchestrator/ban-list", json={"symbols": ["SAIL"], "as_of": "2026-10-08", "source": "MANUAL",
                                                             "header_trade_date": "2026-10-08", "require_today": True})
        assert ok.status_code == 200
        load = BanListStore(db).load_for(DAY)
        assert load["source"] == "MANUAL" and load["file_trade_date"] == "2026-10-08" and load["names"] == ["SAIL"]
        state = client.get("/api/orchestrator/ban-list/state")
        assert state.status_code == 200 and "check" in state.json()

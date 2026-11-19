"""Owner 20 Nov 2026 ("I will log in to Kite at 15:00; the system must be able to download all the required details"):
scripts/late_login_check.py prints one PASS / WAIT / FAIL line per item after the login. Fixed clock, a fake web origin, no
live service is touched; the script must stay read-only (GET only, no Kite, no secret)."""
from __future__ import annotations

import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import late_login_check as llc  # noqa: E402

IST = llc.IST
NOW = datetime(2026, 11, 20, 15, 5, tzinfo=IST)
LOGIN = "2026-11-20T09:30:30+00:00"        # 15:00:30 IST


def minutes(first="09:15", last="15:03"):
    out, t = [], datetime(2026, 11, 20, int(first[:2]), int(first[3:]), tzinfo=IST)
    stop = datetime(2026, 11, 20, int(last[:2]), int(last[3:]), tzinfo=IST)
    while t <= stop:
        out.append({"date": t.isoformat(), "open": 1, "high": 1, "low": 1, "close": 1, "volume": 0})
        t += timedelta(minutes=1)
    return out


SCHEDULE = {"date": "2026-11-20", "state": "OPEN", "verified": True,
            "segments": {"CM_CAS": {"continuous": ["09:15", "15:15"]}, "CM_NONCAS": {"continuous": ["09:15", "15:30"]},
                         "FO": {"continuous": ["09:15", "15:40"]}}}


def good_pages():
    job = lambda name, status="SUCCESS", session="2026-11-19", **more: {"job": name, "status": status, "session": session, **more}  # noqa: E731
    return {
        "/home": (200, None),
        "/api/ideas/health": (200, {"zerodha": "connected", "insight_detail": "Kite accepted the access token",
                                    "session_schedule": SCHEDULE,
                                    "workers": {"ideas_worker": {"state": "running", "seconds_since_heartbeat": 2.0}},
                                    "nifty_context": {"runs": 12, "last_error": None, "last_run_at": "15:04"}}),
        "/api/broker/kite/accounts": (200, {"accounts": [
            {"account": "primary", "label": "Account A", "connected": True, "tokenExpired": False, "tokenUnverified": False,
             "connectedSince": LOGIN},
            {"account": "second", "label": "Account B", "connected": True, "tokenExpired": False, "tokenUnverified": False,
             "connectedSince": LOGIN}]}),
        "/api/shell/stream": (200, {"state": "connected", "connected": True, "ticking": 220, "lastTickAgeS": 1.2}),
        "/api/ideas/view/system/health": (200, {"parts": {"collection": {"body": {"ticks": {"accepted": 1000}}}}}),
        "/api/ideas/operations/events?event=rewarm_after_late_login&limit=50": (200, {"items": [
            {"timestamp": "2026-11-20T09:30:40+00:00", "data": {"fields": {"day": "2026-11-20"}}}]}),
        "/api/ideas/operations/events?event=gap_refilled&limit=50": (200, {"items": [
            {"timestamp": "2026-11-20T09:31:10+00:00", "data": {"fields": {"failed": 0, "refilled": 221}}}]}),
        "/api/ideas/operations/events?event=kite_session_invalid&limit=50": (200, {"items": []}),
        "/api/broker/zerodha/candles/history?symbol=NIFTY&interval=minute&range=1D": (200, {"candles": minutes()}),
        "/api/broker/zerodha/candles/history?symbol=RELIANCE&interval=minute&range=1D": (200, {"candles": minutes()}),
        "/api/trades/health/ready": (200, {"personal_sync": {"last_sync_status": "OK",
                                                              "last_ok_sync_at": "2026-11-20T09:31:00+00:00", "last_error": None,
                                                              "account_reads": {"reason": "poll"}}}),
        "/api/ideas/batch-health": (200, {"jobs": [job("capture_recover"), job("session_backfill"), job("backtest_fetch"),
                                                   job("live_reconcile")]}),
        "/api/ideas/view/system/readiness": (200, {"parts": {"readiness": {"body": {"stages": [
            {"id": "AUTH_READY", "title": "Kite login", "ok": True, "words": "ok"}]}}}}),
    }


class FakeEnv(llc.Env):
    def __init__(self, pages, ticks=(1000, 1900)):
        self.pages, self.asked, self.ticks = pages, [], list(ticks)

    def http(self, path, timeout=20.0):
        self.asked.append(path)
        if path == "/api/ideas/view/system/health":
            accepted = self.ticks.pop(0) if self.ticks else self.ticks_last
            self.ticks_last = accepted
            return 200, {"parts": {"collection": {"body": {"ticks": {"accepted": accepted}}}}}
        return self.pages.get(path, (None, None))

    def logs(self, container, since="10m"):
        return []

    def now(self):
        return NOW.astimezone(timezone.utc)

    def sleep(self, seconds):
        pass


def lines(items):
    return {i.name: i.status for i in items}


def test_a_good_late_login_has_no_fail_and_the_chain_jobs_wait_for_16_00():
    env = FakeEnv(good_pages())
    items = llc.run_checks(env, 12)
    status = lines(items)
    assert FAIL_NONE(status), [i.text() for i in items if i.status == llc.FAIL]
    assert status["Kite token Account A"] == llc.PASS and status["Kite token Account B"] == llc.PASS
    assert status["Collector stream"] == llc.PASS and status["Collector counters"] == llc.PASS
    assert status["Collector re-warm"] == llc.PASS and status["Today's bars NIFTY"] == llc.PASS
    assert status["Ideas pass"] == llc.PASS and status["Trades sync"] == llc.PASS
    assert status["Job capture_recover"] == llc.WAIT and status["Job session_backfill"] == llc.WAIT
    assert "16:00" in next(i.line for i in items if i.name == "Job capture_recover")
    assert llc.verdict(items)[1] == 0


def FAIL_NONE(status):
    return llc.FAIL not in status.values()


def test_every_failing_item_says_what_to_do():
    pages = good_pages()
    pages["/api/broker/kite/accounts"] = (200, {"accounts": [
        {"account": "primary", "label": "Account A", "connected": False, "tokenExpired": False, "connectedSince": None},
        {"account": "second", "label": "Account B", "connected": True, "tokenExpired": False, "tokenUnverified": False,
         "connectedSince": "2026-11-19T01:42:23+00:00"}]})
    pages["/api/broker/zerodha/candles/history?symbol=NIFTY&interval=minute&range=1D"] = (200, {"candles": minutes("15:00", "15:02")})
    pages["/api/ideas/operations/events?event=gap_refilled&limit=50"] = (200, {"items": [
        {"timestamp": "2026-11-20T09:31:10+00:00", "data": {"fields": {"failed": 7}}}]})
    env = FakeEnv(good_pages() | pages, ticks=(1000, 1000))
    items = llc.run_checks(env, 12)
    status = lines(items)
    assert status["Kite token Account A"] == llc.FAIL                  # not logged in
    assert status["Kite token Account B"] == llc.FAIL                  # the login is from yesterday (before the 06:00 reset)
    assert status["Collector counters"] == llc.FAIL                    # no tick accepted in the wait
    assert status["Today's bars NIFTY"] == llc.FAIL and "09:15" in next(i.line for i in items if i.name == "Today's bars NIFTY")
    assert status["Collector re-warm"] == llc.WAIT                     # 7 symbol reads failed: asked again by the collector
    assert all(i.action for i in items if i.status == llc.FAIL)
    assert llc.verdict(items)[1] == 1


def test_a_job_still_waiting_for_the_login_after_the_chain_started_is_a_fail():
    global NOW
    pages = good_pages()
    pages["/api/ideas/batch-health"] = (200, {"jobs": [
        {"job": "capture_recover", "status": "FAILED", "session": "2026-11-20", "failure_class": "LOGIN_NEEDED",
         "retry_stopped": True},
        {"job": "session_backfill", "status": "SUCCESS", "session": "2026-11-20"},
        {"job": "backtest_fetch", "status": "SUCCESS", "session": "2026-11-20"},
        {"job": "live_reconcile", "status": "SUCCESS", "session": "2026-11-20"}]})
    keep, NOW = NOW, datetime(2026, 11, 20, 16, 20, tzinfo=IST)
    try:
        items = llc.run_checks(FakeEnv(pages), 12)
    finally:
        NOW = keep
    status = lines(items)
    assert status["Jobs waiting for the login"] == llc.FAIL and status["Job capture_recover"] == llc.FAIL
    assert status["Job session_backfill"] == llc.PASS


def test_the_morning_before_the_login_is_not_a_pass():
    pages = good_pages()
    pages["/api/broker/kite/accounts"] = (200, {"accounts": [
        {"account": "primary", "label": "Account A", "connected": True, "tokenExpired": True, "connectedSince": "2026-11-19T01:41:50+00:00"}]})
    items = llc.run_checks(FakeEnv(pages), 12)
    assert lines(items)["Kite token Account A"] == llc.FAIL


def test_a_non_trading_day_says_so_and_checks_nothing():
    pages = good_pages()
    pages["/api/ideas/health"] = (200, {"session_schedule": {"date": "2026-11-20", "state": "WEEKEND", "verified": True}})
    items = llc.run_checks(FakeEnv(pages), 12)
    assert [i.status for i in items] == [llc.WAIT] and llc.verdict(items)[1] == 0


def test_the_check_is_read_only():
    """GET only: no write method, no Kite login or token call, no credential file, no docker command beyond logs."""
    source = (SCRIPTS / "late_login_check.py").read_text(encoding="utf-8")
    assert not re.search(r"method=[\"'](POST|PUT|PATCH|DELETE)", source) and "urlopen(urllib.request.Request(f\"{WEB}{path}\", method=\"GET\")" in source
    assert not re.search(r"\.env\b|access_token|api_secret|kite/login|/api/kite/|service-write|docker\", \"(exec|restart|stop|start|rm)", source)
    env = FakeEnv(good_pages())
    llc.run_checks(env, 12)
    assert env.asked and all(path.startswith("/api/") or path == "/home" for path in env.asked)
    assert not any("service-write" in path or "/login" in path for path in env.asked)

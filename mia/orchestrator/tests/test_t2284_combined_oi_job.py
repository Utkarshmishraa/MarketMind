"""T-2284: the morning job that stores NSE Clearing's combined OI (MWPL) levels of the previous session in decisions.

SIMULATED zips in the real file's column layout (combineoi_<DDMMYYYY>.zip holding combineoi_<DDMMYYYY>.csv), fixed
session dates, mocked NSE and decisions. Fails on the old code: no job module, no MWPL push route, no morning slot.
"""
from __future__ import annotations

import io
import json
import zipfile
from datetime import date, datetime, timedelta, timezone

import httpx
import pytest
from fastapi.testclient import TestClient

from batch_scheduler import jobs as batch_jobs, loop
from market_events import combined_oi
from market_events import sources as src
from orchestrator import api
from orchestrator.ban_list import BanListStore
from orchestrator.clock import IST
from orchestrator.tests.test_runtime import make_settings

SESSION = date(2026, 10, 28)                      # a Wednesday session
FETCHED = datetime(2026, 10, 28, 13, 31, tzinfo=timezone.utc)   # 19:01 IST, after NSE's publication
HEADER = ("Date, ISIN, Scrip Name, NSE Symbol, MWPL, Open Interest, Future Equivalent Open Interest, "
          "Limit for Next Day\n")
GOOD_CSV = (HEADER
            + "28-OCT-2026,INE000S01011,SIMULATED NEAR LTD,SIMNEAR,1000000,900000,724000.5,250000\n"
            + "28-OCT-2026,INE000S01029,SIMULATED BAN LTD,SIMBAN,1000000,1100000,962000,No Fresh Positions\n")
PUSH_BASE = "http://decisions:8001/api/orchestrator/ban-list"
URL = "https://nsearchives.nseindia.com/archives/nsccl/mwpl/combineoi_28102026.zip"


def zipped(csv_text: str, name: str = "combineoi_28102026.csv") -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as archive:
        archive.writestr(name, csv_text)
        archive.writestr(name.replace(".csv", ".xml"), "<simulated/>")
    return buf.getvalue()


def config():
    return {"http": {"min_interval_seconds": 0, "retries": 1},
            "sources": {"nse_fo_ban": {"enabled": True, "push_url": PUSH_BASE},
                        "nse_combined_oi": {"enabled": True, "timeout_seconds": 12, "url_template":
                                            "https://nsearchives.nseindia.com/archives/nsccl/mwpl/combineoi_{DDMMYYYY}.zip"}}}


class Nse:
    def __init__(self, response):
        self.response, self.calls = response, []

    def __call__(self, request):
        self.calls.append((str(request.url), request.headers.get("user-agent", "")))
        return self.response(request) if callable(self.response) else self.response


def http_for(nse):
    return src.PoliteHttp({"min_interval_seconds": 0}, None, 0, transport=httpx.MockTransport(nse),
                          now=lambda: FETCHED, sleep=lambda s: None)


class Decisions:
    def __init__(self, status=200, stored_as_of=None):
        self.status, self.posts, self.stored_as_of = status, [], stored_as_of

    def __call__(self, request):
        if request.method == "GET":
            return httpx.Response(200, json={"as_of": self.stored_as_of, "rows": 0})
        self.posts.append((request.url.path, json.loads(request.content)))
        return httpx.Response(self.status, json={"stored": 2})


@pytest.fixture(autouse=True)
def _no_env_push(monkeypatch):
    monkeypatch.delenv("MARKET_EVENTS_BAN_PUSH_URL", raising=False)


def run(nse, decisions, trading=True, session=SESSION):
    return combined_oi.run(config(), session, http=http_for(nse), trading_day=lambda d: trading,
                           push_transport=httpx.MockTransport(decisions), push_sleep=lambda s: None)


def test_good_file_is_fetched_once_and_pushed_with_its_own_trade_date():
    nse, decisions = Nse(httpx.Response(200, content=zipped(GOOD_CSV))), Decisions()
    code, outcome = run(nse, decisions)
    assert code == 0 and outcome["status"] == "OK" and outcome["rows"] == 2
    assert [u for u, _ in nse.calls] == [URL]                          # ONE request
    assert "MarketMind" not in nse.calls[0][1]                         # the ban-list fetch's browser UA (T-411)
    [(path, body)] = decisions.posts
    assert path == "/api/orchestrator/ban-list/mwpl"
    assert body["as_of"] == "2026-10-28" and body["source_url"] == URL and body["fetched_at"] == FETCHED.isoformat()
    assert {r["symbol"]: r["no_fresh_positions"] for r in body["rows"]} == {"SIMNEAR": False, "SIMBAN": True}


@pytest.mark.parametrize("response", [
    httpx.Response(200, content=zipped(GOOD_CSV.replace("Future Equivalent Open Interest", "Delta OI"))),  # bad header
    httpx.Response(200, content=zipped(GOOD_CSV.replace("724000.5", "n/a"))),                              # bad row
    httpx.Response(200, content=zipped(GOOD_CSV.replace("28-OCT-2026", "27-OCT-2026"))),                   # other day
    httpx.Response(200, content=zipped(GOOD_CSV, name="combineoi_27102026.csv")),                          # wrong member
    httpx.Response(200, content=b"<html>Access denied</html>"),                                           # not a zip
    httpx.Response(404, text="Not Found"),                                                                 # missing day
], ids=["bad-header", "bad-row", "other-day", "wrong-member", "not-zip", "missing-day"])
def test_bad_or_missing_file_writes_nothing(response):
    nse, decisions = Nse(response), Decisions()
    code, outcome = run(nse, decisions)
    assert code == 1 and outcome["status"] == "UNAVAILABLE"
    assert decisions.posts == []                                        # no partial write
    assert len(nse.calls) == 1                                          # one request, no back-to-back retry


def test_non_session_day_does_nothing_and_unverified_day_fails_closed():
    nse, decisions = Nse(httpx.Response(200, content=zipped(GOOD_CSV))), Decisions()
    assert run(nse, decisions, trading=False)[0] == 0
    code, outcome = run(nse, decisions, trading=None)
    assert code == 2 and outcome["status"] == "UNVERIFIED"
    assert nse.calls == [] and decisions.posts == []


def test_push_refused_by_decisions_fails_the_job():
    nse, decisions = Nse(httpx.Response(200, content=zipped(GOOD_CSV))), Decisions(status=422)
    code, outcome = run(nse, decisions)
    assert code == 1 and outcome["status"] == "PUSH_FAILED" and len(decisions.posts) == 1   # a 4xx is not retried


def test_env_push_base_is_the_ban_lists(monkeypatch):
    monkeypatch.setenv("MARKET_EVENTS_BAN_PUSH_URL", "http://decisions:8001/api/orchestrator/ban-list")
    nse, decisions = Nse(httpx.Response(200, content=zipped(GOOD_CSV))), Decisions()
    assert run(nse, decisions)[0] == 0 and decisions.posts[0][0] == "/api/orchestrator/ban-list/mwpl"


# ---------------------------------------------------------------- the push route in the real decisions app
ROWS = [{"symbol": "SIMNEAR", "mwpl": 1000000, "futeq_oi": 724000.5, "no_fresh_positions": False},
        {"symbol": "SIMBAN", "mwpl": 1000000, "futeq_oi": 962000, "no_fresh_positions": True}]


def test_push_route_stores_rows_labelled_with_as_of_and_refuses_bad_files(monkeypatch, tmp_path):
    db = tmp_path / "o.sqlite3"
    monkeypatch.setattr(api, "load_settings", lambda: make_settings(db, insight=False))
    body = {"as_of": "2026-10-28", "rows": ROWS, "source_url": URL, "fetched_at": FETCHED.isoformat()}
    with TestClient(api.create_app()) as client:
        assert client.get("/api/orchestrator/ban-list/mwpl").json()["as_of"] is None
        assert client.post("/api/orchestrator/ban-list/mwpl", json=body,
                           headers={"Origin": "https://evil.example"}).status_code == 403   # cross-site guard
        ok = client.post("/api/orchestrator/ban-list/mwpl", json=body)
        assert ok.status_code == 200 and ok.json() == {"stored": 2, "as_of": "2026-10-28"}
        for bad in ({**body, "rows": []}, {**body, "as_of": "28-10-2026"},
                    {**body, "as_of": (datetime.now(IST).date() + timedelta(days=2)).isoformat()},
                    {**body, "rows": ROWS + [{"symbol": "BAD SYM", "mwpl": 1, "futeq_oi": 0, "no_fresh_positions": False}]},
                    {**body, "rows": [{**ROWS[0], "mwpl": 0}]}, {**body, "rows": [{**ROWS[0], "no_fresh_positions": "no"}]},
                    {**body, "rows": [ROWS[0], ROWS[0]]}):
            assert client.post("/api/orchestrator/ban-list/mwpl", json=bad).status_code == 422
        summary = client.get("/api/orchestrator/ban-list/mwpl").json()
    assert summary["as_of"] == "2026-10-28" and summary["rows"] == 2 and summary["source_url"] == URL
    level = BanListStore(db).mwpl_level("SIMBAN", date(2026, 10, 29))
    assert level["as_of_date"] == "2026-10-28" and level["no_fresh_positions"] is True   # untouched by refused pushes


# ---------------------------------------------------------------- the morning run: the previous session
FRI, HOLIDAY_MON, TUE, THU = date(2026, 10, 16), date(2026, 10, 19), date(2026, 10, 20), date(2026, 10, 29)


def calendar(holidays=(), unknown=()):
    """SIMULATED calendar: weekdays trade except ``holidays``; ``unknown`` days are unverified."""
    def trading_day(day):
        if day in unknown:
            return None
        return day.weekday() < 5 and day not in holidays
    return trading_day


def morning(today, nse, decisions, trading_day):
    return combined_oi.morning(config(), today, http=http_for(nse), trading_day=trading_day,
                               push_transport=httpx.MockTransport(decisions), push_sleep=lambda s: None)


def test_morning_fetches_the_previous_sessions_file_and_labels_it_with_that_date():
    nse, decisions = Nse(httpx.Response(200, content=zipped(GOOD_CSV))), Decisions()
    code, outcome = morning(THU, nse, decisions, calendar())
    assert code == 0 and outcome["as_of"] == "2026-10-28"                # Thursday morning -> Wednesday's file
    assert [u for u, _ in nse.calls] == [URL] and decisions.posts[0][1]["as_of"] == "2026-10-28"


def test_after_a_holiday_monday_the_previous_session_is_friday_and_the_holiday_does_nothing():
    trading = calendar(holidays={HOLIDAY_MON})
    assert combined_oi.previous_session(TUE, trading) == FRI
    friday = GOOD_CSV.replace("28-OCT-2026", "16-OCT-2026")
    nse = Nse(httpx.Response(200, content=zipped(friday, name="combineoi_16102026.csv")))
    decisions = Decisions()
    assert morning(HOLIDAY_MON, nse, decisions, trading) == (0, {"status": "NO_SESSION",
                                                                "reason": "2026-10-19 is not a trading session"})
    assert nse.calls == []
    code, outcome = morning(TUE, nse, decisions, trading)
    assert code == 0 and outcome["as_of"] == "2026-10-16"
    assert nse.calls[0][0].endswith("combineoi_16102026.zip") and decisions.posts[0][1]["as_of"] == "2026-10-16"


def test_an_unverified_day_on_the_way_fails_closed():
    nse, decisions = Nse(httpx.Response(200, content=zipped(GOOD_CSV))), Decisions()
    code, outcome = morning(TUE, nse, decisions, calendar(unknown={HOLIDAY_MON}))
    assert code == 2 and outcome["status"] == "UNVERIFIED" and nse.calls == [] and decisions.posts == []


def test_a_file_already_stored_is_not_fetched_again():
    nse, decisions = Nse(httpx.Response(200, content=zipped(GOOD_CSV))), Decisions(stored_as_of="2026-10-28")
    code, outcome = morning(THU, nse, decisions, calendar())
    assert code == 0 and outcome["status"] == "ALREADY_STORED" and nse.calls == [] and decisions.posts == []


def test_the_morning_slots_are_schedule_anchors_before_the_preopen_and_not_in_the_chain():
    settings = batch_jobs.load_settings()
    assert "combined_oi" not in [j.name for j in settings.jobs]          # never holds the after-close chain
    assert settings.chain_wait_max_minutes == 60
    schedule = batch_jobs.load_loop_schedule()
    from market_schedule import is_anchor
    assert schedule.combined_oi_slots and all(is_anchor(s) for s in schedule.combined_oi_slots)
    day = schedule.on(THU)
    assert [t.strftime("%H:%M") for t in day.combined_oi_slots] == ["08:10", "08:35"]
    assert all(t < day.day_hold_start for t in day.combined_oi_slots)    # before the hold and the 09:00 pre-open


def test_the_loop_starts_combined_oi_once_per_missed_slot_set_on_a_session_morning(monkeypatch):
    monkeypatch.setattr(loop, "session_day", lambda d: d == THU)
    state = loop.LoopState(started_at=datetime(2026, 10, 29, 8, 0, tzinfo=IST), batch_on_start_done=True)
    assert "combined_oi" not in loop.due_actions(datetime(2026, 10, 29, 8, 5, tzinfo=IST), state)
    assert "combined_oi" in loop.due_actions(datetime(2026, 10, 29, 8, 11, tzinfo=IST), state)
    assert "combined_oi" not in loop.due_actions(datetime(2026, 10, 29, 8, 20, tzinfo=IST), state)
    assert "combined_oi" in loop.due_actions(datetime(2026, 10, 29, 8, 36, tzinfo=IST), state)
    other = loop.LoopState(started_at=datetime(2026, 10, 30, 8, 0, tzinfo=IST), batch_on_start_done=True)
    assert "combined_oi" not in loop.due_actions(datetime(2026, 10, 30, 8, 11, tzinfo=IST), other)   # not a session
    assert loop.COMBINED_OI[1][-2:] == ["market_events.combined_oi", "--previous-session"]

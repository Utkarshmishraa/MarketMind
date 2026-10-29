"""T-2284: the after-close job that stores NSE Clearing's combined OI (MWPL) levels in decisions.

SIMULATED zips in the real file's column layout (combineoi_<DDMMYYYY>.zip holding combineoi_<DDMMYYYY>.csv), fixed
session dates, mocked NSE and decisions. Fails on the old code: no job module, no MWPL push route, no chain slot.
"""
from __future__ import annotations

import io
import json
import zipfile
from datetime import date, datetime, timedelta, timezone

import httpx
import pytest
from fastapi.testclient import TestClient

from batch_scheduler import jobs as batch_jobs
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
    def __init__(self, status=200):
        self.status, self.posts = status, []

    def __call__(self, request):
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


# ---------------------------------------------------------------- the chain slot
def test_one_chain_slot_waits_for_nse_publication_from_market_schedule():
    settings = batch_jobs.load_settings()
    names = [j.name for j in settings.jobs]
    assert names.count("combined_oi") == 1 and names[-2:] == ["combined_oi", "chain_summary"]
    job = settings.jobs[names.index("combined_oi")]
    assert job.module == "market_events.combined_oi" and job.argv(SESSION) == ["--session", "2026-10-28"]
    assert job.not_before and "." in job.not_before                     # a schedule anchor, not a clock literal
    at, _ = batch_jobs.not_before_at(settings, job, SESSION)
    assert at == datetime(2026, 10, 28, 19, 0, tzinfo=IST)               # after the latest seen Last-Modified 18:58 IST
    chain_start = job.due_at(SESSION, settings.close_on(SESSION))
    assert (at - chain_start).total_seconds() <= settings.chain_wait_max_minutes * 60   # waited for, never DEFERRED

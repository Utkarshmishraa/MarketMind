"""T-3187 made automatic (owner 7 Nov): the after-close chain's backfill of one session. Old behaviour: the owner ran it by hand, a
nightly run would have wiped a row's earlier sessions, every stock was read even when its stream bars were complete, and no report
existed. SIMULATED candles and stream bars, a fake market-data, a fixed clock, the real session calendar; no network and no Kite."""
from __future__ import annotations

import asyncio
import json
from datetime import date, datetime, timedelta

import httpx
import pytest

from backtest.kite_session import KiteSessionInvalid
from backtest.tools import backfill_coverage as bc
from backtest.tools import fetch_minute_history as fmh
from backtest.tools import session_backfill as job
from collector.store import ParquetStore
from collector.types import Bar
from jobs.jobs import load_settings

IST = fmh.IST
SESSION = "2026-11-06"
EVENING = datetime(2026, 11, 6, 21, 0, tzinfo=IST)
IN_FREEZE = datetime(2026, 11, 9, 11, 0, tzinfo=IST)


def rows(day: str, n: int = 5) -> list:
    t = datetime.fromisoformat(f"{day}T09:15:00")
    return [[(t + timedelta(minutes=i)).strftime("%Y-%m-%dT%H:%M:%S+0530"), 100.0, 100.0, 100.0, 100.0, 10] for i in range(n)]


class FakeMarketData:
    """market-data as the shared client sees it. ``fail``: symbol token -> a status, or an exception to raise."""

    def __init__(self, tokens, day=SESSION, fail=None):
        self.tokens, self.day, self.fail, self.reads = tokens, day, fail or {}, []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def get(self, url, params=None, headers=None):
        request = httpx.Request("GET", url)
        if "/instruments/" in url:
            listed = self.tokens if url.endswith("/NSE") else {}
            body = {"provider": "KITE", "exchange": url.rsplit("/", 1)[-1], "instruments": [{"tradingsymbol": s, "instrument_token": t} for s, t in listed.items()]}
            return httpx.Response(200, json=body, request=request)
        token = int(url.split("/historical/")[1].split("/")[0])
        self.reads.append(token)
        failure = self.fail.get(token)
        if isinstance(failure, Exception):
            raise failure
        if failure:
            return httpx.Response(failure, json={"detail": {"code": "TOKEN_EXPIRED" if failure == 403 else "BAD"}}, request=request)
        return httpx.Response(200, json={"provider": "KITE", "candles": rows(self.day)}, request=request)


@pytest.fixture
def data(tmp_path):
    day = tmp_path / "universe" / "day"
    day.mkdir(parents=True)
    for symbol in ("AAA", "BBB", "CCC"):
        (day / f"{symbol}.json").write_text(json.dumps({"symbol": symbol, "interval": "day", "instrument_token": 1, "source": "KITE_HISTORICAL", "candles": [[f"{SESSION}T00:00:00+0530", 1, 1, 1, 1, 1]]}), encoding="utf-8")
    catalogue = tmp_path / "catalogue"
    catalogue.mkdir()
    (catalogue / "nfo_options.json").write_text(json.dumps({"rows": []}), encoding="utf-8")
    return tmp_path


def run(data, market, now=EVENING, session=SESSION, max_reads=None):
    return asyncio.run(job.run(data, session, max_reads=max_reads, client_factory=lambda: market, clock=lambda: now))


def report_of(data, session=SESSION) -> dict:
    return json.loads((data / "reconcile" / f"backfill_coverage-{session}.json").read_text(encoding="utf-8"))


def stream(data, symbol, minutes, session=SESSION):
    day = date.fromisoformat(session)
    first = datetime.combine(day, datetime.min.time(), IST).replace(hour=9, minute=15)
    ParquetStore(data / "market_minds").write_bars(symbol, day, [
        Bar(symbol, "1m", first + timedelta(minutes=i), 1.0, 1.0, 1.0, 1.0, 10, "TICKS", 1) for i in range(minutes)])


def ledger_of(data) -> dict:
    return json.loads((data / "minute_history" / fmh.LEDGER_FILE).read_text(encoding="utf-8"))


def test_the_job_is_in_the_chain_on_its_own_budget_for_the_session_just_closed():
    (entry,) = [j for j in load_settings().jobs if j.name == "session_backfill"]
    assert entry.kite_heavy and entry.trading_days_only and entry.catch_up == "each" and entry.depends_on == ("market-data",)
    assert list(entry.argv(date(2026, 11, 6)))[-4:] == ["--session", SESSION, "--max-reads", "1200"]
    assert entry.not_before == "day_bars_final"


def test_a_night_reads_the_session_and_reports_beside_the_capture_check(data):
    market = FakeMarketData({"AAA": 1, "BBB": 2, "CCC": 3})
    out = run(data, market)
    assert out["read"] == 3 and out["stopped"] is None and sorted(market.reads) == [1, 2, 3]
    report = report_of(data)
    assert report["state"] == bc.COMPLETE and report["reads"] == 3
    assert report["plain"].startswith("Fri 6 Nov minute backfill from Kite: stocks without derivatives 3 of 3 have minutes")
    assert "3 Kite reads." in report["plain"]


def test_the_next_night_keeps_the_earlier_sessions_of_a_row(data):
    run(data, FakeMarketData({"AAA": 1, "BBB": 2, "CCC": 3}))
    next_day = "2026-11-09"
    run(data, FakeMarketData({"AAA": 1, "BBB": 2, "CCC": 3}, day=next_day), now=datetime(2026, 11, 9, 21, 0, tzinfo=IST), session=next_day)
    ledger = ledger_of(data)
    assert set(ledger["rows"]["NON_FNO_STOCK:AAA"]["sessions"]) == {SESSION, next_day}
    assert (ledger["first"], ledger["last"]) == (SESSION, next_day)
    assert report_of(data)["session"] == SESSION                     # each session its own report


def test_a_second_pass_reads_nothing_again(data):
    run(data, FakeMarketData({"AAA": 1, "BBB": 2, "CCC": 3}))
    market = FakeMarketData({"AAA": 1, "BBB": 2, "CCC": 3})
    assert run(data, market)["read"] == 0 and market.reads == []
    assert report_of(data)["reads"] == 3                             # the night's reads, also on the resumed pass


def test_a_stock_with_every_stream_minute_costs_no_read(data):
    stream(data, "AAA", fmh.expected_minutes(SESSION, fmh.NON_FNO))
    market = FakeMarketData({"AAA": 1, "BBB": 2, "CCC": 3})
    out = run(data, market)
    assert out["stream"] == 1 and sorted(market.reads) == [2, 3]
    row = ledger_of(data)["rows"]["NON_FNO_STOCK:AAA"]
    assert row["outcome"] == fmh.STREAM_COMPLETE and row["sessions"][SESSION]["state"] == "STREAM"
    assert "1 complete on the stream" in report_of(data)["plain"]


def _capture(data, **over):
    folder = data / "reconcile"
    folder.mkdir(exist_ok=True)
    (folder / f"capture-{SESSION}.json").write_text(json.dumps({"session": SESSION, "verdict": "COMPLETE", "stocks": {"outage_minutes": []}, **over}), encoding="utf-8")


def test_a_thin_stream_stock_is_complete_only_with_a_capture_check_and_no_outage_it_sat_through(data):
    stream(data, "AAA", 50)                                          # thin: 09:15-10:04 only
    assert not fmh.stream_complete(data, "AAA", SESSION, None)       # no check to rely on: only every minute counts
    _capture(data)
    assert fmh.stream_complete(data, "AAA", SESSION, fmh.read_capture_check(data, SESSION))
    _capture(data, stocks={"outage_minutes": ["11:03"]})
    assert not fmh.stream_complete(data, "AAA", SESSION, fmh.read_capture_check(data, SESSION))
    _capture(data, stocks={"outage_minutes": ["09:30"]})
    assert fmh.stream_complete(data, "AAA", SESSION, fmh.read_capture_check(data, SESSION))
    _capture(data, verdict="UNVERIFIED")
    assert not fmh.stream_complete(data, "AAA", SESSION, fmh.read_capture_check(data, SESSION))
    assert not fmh.stream_complete(data, "BBB", SESSION, None)       # no bars at all


def test_no_login_stops_with_the_ledger_and_a_waiting_report(data):
    market = FakeMarketData({"AAA": 1, "BBB": 2, "CCC": 3}, fail={2: 403})
    with pytest.raises(KiteSessionInvalid):
        run(data, market)
    assert report_of(data)["state"] == bc.WAITING_LOGIN and "after the next login" in report_of(data)["plain"]
    resumed = FakeMarketData({"AAA": 1, "BBB": 2, "CCC": 3})
    run(data, resumed)
    assert sorted(resumed.reads) == [2, 3]                           # after the login it carries on, AAA is not read again
    assert report_of(data)["state"] == bc.COMPLETE


def test_market_data_gone_stops_the_run_instead_of_marking_every_symbol(data, monkeypatch):
    monkeypatch.setattr(fmh.asyncio, "sleep", lambda _s: asyncio.sleep(0))
    market = FakeMarketData({"AAA": 1, "BBB": 2, "CCC": 3}, fail={2: httpx.ConnectError("refused")})
    with pytest.raises(httpx.ConnectError):
        run(data, market)
    assert report_of(data)["state"] == bc.WAITING and "NON_FNO_STOCK:CCC" not in ledger_of(data)["rows"]


def test_a_refused_session_stays_due_after_a_later_session_answered(data):
    market = FakeMarketData({"AAA": 1, "BBB": 2, "CCC": 3}, fail={1: 400})
    out = run(data, market)
    assert out["failed"] == 1 and "1 refused or failed" in report_of(data)["plain"]
    next_day = "2026-11-09"
    run(data, FakeMarketData({"AAA": 1, "BBB": 2, "CCC": 3}, day=next_day), now=datetime(2026, 11, 9, 21, 0, tzinfo=IST), session=next_day)
    again = FakeMarketData({"AAA": 1, "BBB": 2, "CCC": 3})
    run(data, again)
    assert again.reads == [1]


def test_refused_in_the_freeze_and_a_spent_budget_defer_to_the_next_pass(data):
    market = FakeMarketData({"AAA": 1, "BBB": 2, "CCC": 3})
    frozen = run(data, market, now=IN_FREEZE)
    assert market.reads == [] and "change freeze" in frozen["stopped"] and report_of(data)["state"] == bc.WAITING
    spent = run(data, market, max_reads=2)
    assert spent["read"] == 2 and "budget of 2" in spent["stopped"]
    assert report_of(data)["state"] == bc.WAITING and "next pass carries on" in report_of(data)["plain"]
    assert run(data, market, max_reads=2)["read"] == 1


def test_a_session_before_the_span_is_not_asked(data):
    market = FakeMarketData({"AAA": 1, "BBB": 2, "CCC": 3})
    out = run(data, market, session="2026-10-23")
    assert out["report"] is None and market.reads == [] and not (data / "reconcile").exists()


def test_a_thin_stream_stock_is_not_complete_for_minutes_a_late_login_filled_for_the_others(data):
    """Late-login readiness (20 Nov 2026): the F&O stocks were filled from Kite for the morning, so the capture check names no
    outage, only ``stream_missed_minutes``. Old rule: the stock recorded from 10:05 on (thin file) counted as complete."""
    stream(data, "AAA", 50)                                          # 09:15-10:04
    _capture(data, stocks={"outage_minutes": [], "stream_missed_minutes": ["09:30"]})
    assert fmh.stream_complete(data, "AAA", SESSION, fmh.read_capture_check(data, SESSION))     # it holds 09:30
    _capture(data, stocks={"outage_minutes": [], "stream_missed_minutes": ["10:30"]})
    assert not fmh.stream_complete(data, "AAA", SESSION, fmh.read_capture_check(data, SESSION))

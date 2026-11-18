"""Owner review brief (Phase 4): after a run the owner can tell, per caller and per run, how many history reads were
asked, served from the cache, partly cached, joined, sent to Kite, retried, throttled, empty, failed, re-read and
skipped, and how many REAL Kite HTTP calls they cost. SIMULATED Kite and a SIMULATED market-data only (httpx
MockTransport, fixed clocks, no network, no sleeps).

Old code: /health showed only requests / hits / misses / coalesced / upstream_calls per caller (``upstream_calls`` a
logical count that reads like Kite calls); the transport counted Kite calls per endpoint family only; a history answer
said nothing of its cost, so a batch tool could not report what its run cost and its retries were counted nowhere."""
from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timedelta

import httpx
import pytest
from fastapi.testclient import TestClient

import kite_limiter
from market_data import api as api_mod
from market_data import history_days as hd
from market_data import kite as kite_mod
from market_data.chain import InsightData
from market_data.kite import CALLER, READ, KiteClient, KiteError
from market_data.options import IST
from market_data.snapshots import SnapshotStore
from shared.contracts import market_data_client as mdc

NOW = datetime(2026, 10, 23, 11, 0, 30, tzinfo=IST)          # Friday, in session


def bars(start: datetime, end: datetime) -> list[list]:
    """Every 5-minute bar of a weekday session with open in [start, end] (the synthetic Kite answer)."""
    out, d = [], start.date()
    while d <= end.date():
        if d.weekday() < 5:
            t = datetime(d.year, d.month, d.day, 9, 15)
            while t < datetime(d.year, d.month, d.day, 15, 30):
                if start <= t <= end and t <= NOW.replace(tzinfo=None):
                    out.append([t.strftime("%Y-%m-%dT%H:%M:%S+0530"), 100, 101, 99, 100.5, 10])
                t += timedelta(minutes=5)
        d += timedelta(days=1)
    return out


@pytest.fixture
def kite(tmp_path, monkeypatch):
    monkeypatch.setattr(kite_mod, "read_session_credentials", lambda: ("SIMULATED-key", "SIMULATED-token"))
    monkeypatch.setattr(api_mod, "read_session_credentials", lambda: (None, None))     # /health: no token check call

    async def acquire(_family, account=None):
        return None
    monkeypatch.setattr(kite_limiter, "acquire", acquire)
    monkeypatch.setattr(kite_limiter, "rest_after_429", lambda *a, **k: 0.0)
    monkeypatch.setattr(kite_limiter, "rest_left", lambda *a, **k: 0.0)
    monkeypatch.setattr(kite_limiter, "note_event", lambda *a, **k: None)
    state = {"calls": [], "gate": None, "status": 200, "empty": False}

    async def handler(request: httpx.Request):
        params = dict(request.url.params)
        state["calls"].append(params)
        if state["gate"] is not None:
            await state["gate"].wait()
        if state["status"] != 200:
            return httpx.Response(state["status"], json={"status": "error", "error_type": "GeneralException"})
        found = [] if state["empty"] else bars(datetime.fromisoformat(params["from"]),
                                               datetime.fromisoformat(params["to"]))
        return httpx.Response(200, json={"status": "success", "data": {"candles": found}})

    client = KiteClient(tmp_path, client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    client.candle_cache = hd.HistoryDays(None, now=lambda: NOW)
    return client, state


def test_each_answer_says_what_it_cost_and_health_counts_kite_calls_where_they_are_sent(kite, tmp_path):
    client, state = kite
    app = api_mod.create_app(data=InsightData(client), store=SnapshotStore(tmp_path / "s.db"), record=False)
    who = {"X-MarketMind-Caller": "backtest"}
    with TestClient(app) as http:
        def read(first: str, last: str) -> dict:
            answer = http.get("/api/market/historical/5/5minute", headers=who,
                              params={"from": f"2026-10-{first} 00:00:00", "to": f"2026-10-{last} 23:59:59"})
            assert answer.status_code == 200
            return answer.json()["read"]
        first = read("20", "22")
        again = read("20", "22")
        wider = read("16", "22")                    # 20-22 held: only 16-19 is asked
        health = http.get("/health").json()["historical_cache"]
    assert first == {"outcome": "miss", "partial": False, "kite_calls": 1}
    assert again == {"outcome": "hit", "partial": False, "kite_calls": 0}
    assert wider == {"outcome": "miss", "partial": True, "kite_calls": 1}
    assert [c["from"] for c in state["calls"]] == ["2026-10-20 00:00:00", "2026-10-16 00:00:00"]
    assert state["calls"][1]["to"] == "2026-10-19 23:59:59"
    row = health["by_caller"]["backtest"]
    assert (row["requests"], row["hits"], row["misses"], row["partial"], row["upstream_calls"]) == (3, 1, 2, 1, 2)
    assert row["kite_http"]["kite_calls"] == 2 == len(state["calls"]) == health["kite_http"]["kite_calls"]


def test_a_read_that_joins_an_in_flight_call_costs_no_kite_call(kite):
    client, state = kite
    window = (datetime(2026, 10, 20), datetime(2026, 10, 22, 23, 59, 59))

    async def one(caller: str) -> dict:
        CALLER.set(caller)
        record: dict = {}
        READ.set(record)
        await client.historical(5, "5minute", *window, oi=False)
        return kite_mod.read_cost(record)

    async def run():
        state["gate"] = asyncio.Event()
        leader = asyncio.ensure_future(one("ideas"))
        while not state["calls"]:
            await asyncio.sleep(0)
        joiner = asyncio.ensure_future(one("backtest"))
        while client.candle_cache.stats()["coalesced"] < 1:
            await asyncio.sleep(0)
        state["gate"].set()
        return await asyncio.gather(leader, joiner)
    leader, joiner = asyncio.run(run())
    assert leader["kite_calls"] == 1 and joiner == {"outcome": "coalesced", "partial": False, "kite_calls": 0}
    assert len(state["calls"]) == 1
    assert client.history_http["ideas"]["kite_calls"] == 1 and "backtest" not in client.history_http


async def as_caller(caller: str, coro):
    CALLER.set(caller)
    return await coro


def test_an_error_is_counted_as_failed_and_never_held_as_a_settled_empty_answer(kite):
    client, state = kite
    window = (datetime(2026, 10, 19), datetime(2026, 10, 20, 23, 59, 59))   # final days of a never-seen token
    state["status"] = 500
    with pytest.raises(KiteError):
        asyncio.run(as_caller("replay-lab", client.historical(77, "5minute", *window, oi=False)))
    stats = client.candle_cache.stats()
    assert stats["by_caller"]["replay-lab"]["upstream_errors"] == 1
    assert stats["empty_once"] == stats["empty_recorded"] == 0 and stats["entries"] == 0
    assert client.history_http["replay-lab"]["http_errors"] == 1
    state["status"], state["empty"] = 200, True
    asyncio.run(as_caller("replay-lab", client.historical(77, "5minute", *window, oi=False)))   # asked again
    assert len(state["calls"]) == 2
    row = client.candle_cache.stats()["by_caller"]["replay-lab"]
    assert row["empty_once"] == 2                                            # now Kite's answer: two final days
    assert client.history_http["replay-lab"]["empty"] == 1


def test_a_kite_429_is_counted_as_throttled(kite):
    client, state = kite
    state["status"] = 429
    record: dict = {}

    async def run():
        CALLER.set("backtest")                      # inside the run: a context var set here never leaks to other tests
        READ.set(record)
        await client.historical(5, "5minute", datetime(2026, 10, 20), datetime(2026, 10, 20, 23, 59, 59), oi=False)
    with pytest.raises(KiteError):
        asyncio.run(run())
    assert client.history_http["backtest"]["http_429"] == 1 and client.history_http["backtest"]["kite_calls"] == 1
    assert kite_mod.read_cost(record) == {"outcome": "error", "partial": False, "kite_calls": 1, "http_429": 1}


# -- the batch tools' side: one run's numbers from market-data's answers ----------------------------------------------
def market_data(answers: list):
    """A SIMULATED market-data: each request takes the next (status, body) of ``answers``."""
    sent = []

    def handler(request: httpx.Request):
        sent.append(dict(request.url.params))
        status, body = answers[len(sent) - 1]
        return httpx.Response(status, json=body)
    return httpx.AsyncClient(transport=httpx.MockTransport(handler)), sent


def ok(candles: list, **read) -> dict:
    return {"provider": "KITE", "candles": candles, "read": {"outcome": "miss", "partial": False, "kite_calls": 1,
                                                             **read}}


def test_the_minute_tool_counts_its_retries_and_reports_kite_calls_from_the_answers(caplog):
    from backtest.tools import fetch_minute_history as fmh
    client, sent = market_data([
        (503, {"detail": "busy", "status": "BUSY", "read": {"outcome": "error", "kite_calls": 0, "refused": 1}}),
        (200, ok([["2026-10-20T09:15:00+0530", 1, 1, 1, 1, 1]])),
        (200, ok([], outcome="hit", kite_calls=0)),
    ])
    clock = iter(range(0, 1000, 30))

    async def sleep(_s):
        return None

    async def run():
        with mdc.history_run("minute history", clock=lambda: next(clock)) as hist:
            with hist.stage("reads"):
                await fmh.fetch(client, None, None, None, 5, "minute", datetime(2026, 10, 20, tzinfo=IST),
                                datetime(2026, 10, 20, 23, 59, 59, tzinfo=IST), sleep=sleep)
                await fmh.fetch(client, None, None, None, 6, "minute", datetime(2026, 10, 20, tzinfo=IST),
                                datetime(2026, 10, 20, 23, 59, 59, tzinfo=IST), sleep=sleep)
            hist.skip(4)
        return hist
    with caplog.at_level(logging.INFO, logger="history_reads"):
        hist = asyncio.run(run())
    r = hist.result()
    assert len(sent) == 3
    assert (r["asked"], r["retries"], r["failed"], r["from_cache"], r["sent_upstream"], r["kite_calls"]) == (2, 1, 0, 1, 1, 1)
    assert (r["throttled"], r["kite_queue_refused"], r["empty"], r["skipped"], r["symbols"]) == (1, 1, 1, 4, 2)
    assert r["intervals"] == ["minute"] and r["stages"] == {"reads": 30.0} and r["unlabelled"] == 0
    [line] = [rec for rec in caplog.records if getattr(rec, "log_event", None) == "history_run_summary"]
    assert line.getMessage().startswith("History reads (minute history): 2 asked, 1 from cache, 0 partly cached, "
                                        "0 joined another read, 1 sent to Kite; 1 Kite calls (1 retried, 1 throttled)")
    assert line.log_fields["kite_calls"] == 1


def test_answers_without_a_cost_are_named_never_counted_as_kite_calls():
    client, _sent = market_data([(200, {"provider": "KITE", "candles": []})])

    async def run():
        with mdc.history_run("replay universe") as hist:
            await mdc.historical(client, 5, "day", datetime(2026, 10, 1), datetime(2026, 10, 20, 23, 59, 59))
        return hist
    hist = asyncio.run(run())
    assert hist.result()["kite_calls"] == 0 and hist.result()["unlabelled"] == 1
    assert hist.line().endswith("1 answers carried no cost, so their Kite calls are not counted")


def test_the_backtest_fetch_counts_its_retries_and_a_final_failure():
    from backtest.core import data
    config = {"fetch": {"retries": 2, "retry_backoff_seconds": 0, "rate_limit_per_second": 1000}}
    pacer = data.Pacer(config, now=lambda: datetime(2026, 11, 21, 12, 0, tzinfo=IST))       # a Saturday: no freeze
    client, sent = market_data([(500, {"detail": "x"}), (200, ok([["2026-10-20T00:00:00+0530", 1, 1, 1, 1, 1]])),
                                (404, {"detail": "no"})])

    async def run():
        with mdc.history_run("backtest night fetch") as hist:
            await data._historical(client, "", {}, pacer, 5, "day", datetime(2026, 10, 20, tzinfo=IST),
                                   datetime(2026, 10, 20, 23, 59, 59, tzinfo=IST), 30, config)
            with pytest.raises(httpx.HTTPStatusError):
                await data._historical(client, "", {}, pacer, 6, "day", datetime(2026, 10, 20, tzinfo=IST),
                                       datetime(2026, 10, 20, 23, 59, 59, tzinfo=IST), 30, config)
        return hist.result()
    r = asyncio.run(run())
    assert len(sent) == 3 and (r["asked"], r["retries"], r["failed"], r["kite_calls"]) == (2, 1, 1, 1)


def test_the_catalogue_cutoff_never_picks_a_later_snapshot(tmp_path):
    from backtest.core.data import snapshot_path_as_of
    folder = tmp_path / "catalogue"
    (folder / "snapshots").mkdir(parents=True)
    for stamp in ("2026-10-14T10:00:00+00:00", "2026-10-15T10:00:00+00:00"):
        name = f"nfo_options_{stamp[:10].replace('-', '')}.json"
        (folder / "snapshots" / name).write_text(json.dumps({"fetched_at": stamp, "rows": []}))
    pick = lambda at: snapshot_path_as_of(datetime.fromisoformat(at), folder)      # noqa: E731
    assert pick("2026-10-14T09:59:59+00:00") is None
    assert pick("2026-10-15T09:59:59+00:00").name == "nfo_options_20261014.json"
    assert pick("2026-10-15T10:00:00+00:00").name == "nfo_options_20261015.json"

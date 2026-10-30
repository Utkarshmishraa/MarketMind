"""T-1973 / T-1985 (live 26-28 Oct: atm-signals 3.1-5.3 s in session against its 500 ms budget, 128 web-server reads).

Root cause: the route formatted all four symbols' strike tables on the event loop for EVERY request, and in session the
signal model sat behind a 3-second clock window, so each window recomputed every symbol and the page's reads queued
behind that computation. Now the answer is computed once per input (recorded-snapshot version + quote batch + snapshot
minute, market_schedule-aware), single flight, off the loop, and in session a read is answered from the last result
(labelled ``as_of`` / ``refreshing``) while one refresh runs. These tests fail on the old code: it formatted the table
once per read (40 formats for 10 reads) and had no ``served`` / ``as_of`` label. SIMULATED snapshots; fixed clock; no
Kite, no network."""
from __future__ import annotations

import asyncio
import threading
from datetime import datetime, timedelta

import httpx
import pytest
from fastapi import FastAPI

from insight_data import atm_api
from insight_data import signals as sg
from insight_data import signals_api as api
from insight_data.tests.test_signals import DAY, build_store

NOW = DAY + timedelta(minutes=151)       # 11:46 IST on the simulated session day


class _Clock:
    at = NOW


def _fixed(module, monkeypatch):
    class Fixed(datetime):
        @classmethod
        def now(cls, tz=None):
            return _Clock.at if tz is None else _Clock.at.astimezone(tz)
    monkeypatch.setattr(module, "datetime", Fixed, raising=False)   # old atm_api had no clock: fails on behaviour


class FakeData:
    """The two InsightData calls the signal routes make; the served chain is never live, so models come from the
    recorded snapshots and ``batch`` stands for one quote batch (the chain's ``built_at``)."""
    batch = "b1"

    def config(self, symbol):
        return {"lot_size": 65, "strike_step": 50}

    async def option_chain_served(self, symbol):
        return {"source": "KITE_STALE", "built_at": self.batch}


@pytest.fixture
def session_app(tmp_path, monkeypatch):
    monkeypatch.setattr(api, "market_session", lambda now=None: {"is_market_open": True})
    _fixed(api, monkeypatch)
    _fixed(atm_api, monkeypatch)
    _Clock.at = NOW
    calls = {"compute": 0, "format": 0}
    gate = threading.Event()
    gate.set()
    real_compute, real_entry = sg.compute, atm_api.symbol_entry

    def compute(*a, **k):
        calls["compute"] += 1
        gate.wait(5)
        return real_compute(*a, **k)

    def entry(*a, **k):
        calls["format"] += 1
        return real_entry(*a, **k)
    monkeypatch.setattr(sg, "compute", compute)
    monkeypatch.setattr(atm_api, "symbol_entry", entry)
    app, data = FastAPI(), FakeData()
    api.install(app, data, build_store(tmp_path, 150))
    yield app, data, calls, gate
    gate.set()


async def _reads(client, n):
    return [r.json() for r in await asyncio.gather(*[client.get("/api/signals/atm-signals") for _ in range(n)])]


def test_one_quote_batch_is_computed_and_formatted_once_for_every_read(session_app):
    app, data, calls, _ = session_app

    async def run():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as client:
            first = await _reads(client, 10)
            again = await _reads(client, 10)          # same batch, same minute: from memory
            return first, again
    first, again = asyncio.run(run())
    symbols = len(atm_api.SYMBOLS)
    assert calls["format"] == symbols, f"20 reads of one batch formatted the table {calls['format']} times"
    assert calls["compute"] == symbols, f"20 reads of one batch computed {calls['compute']} models"
    assert {b["served"] for b in first} == {"computed"} and {b["served"] for b in again} == {"cached"}
    assert all(b["as_of"] == NOW.isoformat() and b["refreshing"] is False for b in first + again)
    assert [b["data"] for b in again] == [first[0]["data"]] * 10


def test_a_new_batch_is_answered_at_once_from_the_last_result_while_one_refresh_runs(session_app):
    app, data, calls, gate = session_app

    async def run():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as client:
            await _reads(client, 1)
            board = app.state.atm_board
            data.batch, _Clock.at = "b2", NOW + timedelta(seconds=3)    # the next quote batch, 3 s later
            gate.clear()                                                # its computation is slow
            during = await asyncio.wait_for(_reads(client, 8), 2)       # never waits for it
            assert board._task is not None and not board._task.done()
            gate.set()
            await board._task
            after = await _reads(client, 1)
            return during, after
    during, after = asyncio.run(run())
    assert {b["served"] for b in during} == {"previous"} and all(b["refreshing"] for b in during)
    assert {b["as_of"] for b in during} == {NOW.isoformat()} and {b["age_seconds"] for b in during} == {3.0}
    symbols = len(atm_api.SYMBOLS)
    assert calls["compute"] == 2 * symbols, f"8 reads during one refresh computed {calls['compute']} models"
    assert after[0]["served"] == "cached" and after[0]["as_of"] == (NOW + timedelta(seconds=3)).isoformat()


def test_off_market_a_failed_refresh_serves_the_last_good_answer_labelled(tmp_path, monkeypatch):
    monkeypatch.setattr(api, "market_session", lambda now=None: {"is_market_open": False})
    _fixed(api, monkeypatch)
    _fixed(atm_api, monkeypatch)
    _Clock.at = NOW
    app = FastAPI()
    store = build_store(tmp_path, 150)
    api.install(app, FakeData(), store)

    def broken(*a, **k):
        raise RuntimeError("store unreadable")

    async def run():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as client:
            good = (await _reads(client, 1))[0]
            monkeypatch.setattr(sg, "compute", broken)
            _Clock.at = NOW + timedelta(days=1)                      # the date turns: the version changes
            await _reads(client, 1)                                  # served at once; the refresh runs (T-2409)
            await asyncio.gather(app.state.atm_board._task, return_exceptions=True)
            return good, (await _reads(client, 1))[0]
    good, later = asyncio.run(run())
    assert good["served"] == "computed" and good["source"] == "KITE_CLOSED"
    assert later["served"] == "previous" and later["as_of"] == NOW.isoformat()
    assert later["refresh_error"].startswith("RuntimeError") and later["data"] == good["data"]


def _closed_app(tmp_path, monkeypatch):
    monkeypatch.setattr(api, "market_session", lambda now=None: {"is_market_open": False})
    _fixed(api, monkeypatch)
    _fixed(atm_api, monkeypatch)
    _Clock.at = NOW
    gate = threading.Event()
    gate.set()
    real_compute = sg.compute

    def compute(*a, **k):
        gate.wait(5)
        return real_compute(*a, **k)
    monkeypatch.setattr(sg, "compute", compute)
    app = FastAPI()
    api.install(app, FakeData(), build_store(tmp_path, 150))
    return app, gate


def test_t2409_off_market_a_changed_version_is_answered_at_once_while_one_refresh_runs(tmp_path, monkeypatch):
    """Live 30 Oct (atm-signals 1.4-2.4 s): off-market every read after the version changed (the date turning, a
    snapshot pruned or restored, the close) waited for all four index models. Old code: these reads wait for the slow
    computation (wait_for times out). Now: the held answer at once, labelled previous / refreshing / as_of."""
    app, gate = _closed_app(tmp_path, monkeypatch)

    async def run():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as client:
            first = (await _reads(client, 1))[0]
            gate.clear()                                             # the next computation is slow
            _Clock.at = NOW + timedelta(days=1)                      # the version changes
            during = await asyncio.wait_for(_reads(client, 4), 2)
            board = app.state.atm_board
            assert board._task is not None and not board._task.done() and board.counters["refreshes"] == 2
            gate.set()
            await board._task
            return first, during, (await _reads(client, 1))[0]
    first, during, after = asyncio.run(run())
    assert {b["served"] for b in during} == {"previous"} and all(b["refreshing"] for b in during)
    assert {b["as_of"] for b in during} == {NOW.isoformat()} and [b["data"] for b in during] == [first["data"]] * 4
    assert after["served"] == "cached" and after["as_of"] == (NOW + timedelta(days=1)).isoformat()


def test_t2409_a_held_live_answer_is_not_shown_once_the_market_has_closed(tmp_path, monkeypatch):
    """Honest labels: an answer computed in session that says KITE_LIVE is never served as 'previous' off-market."""
    app, _ = _closed_app(tmp_path, monkeypatch)

    async def run():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as client:
            await _reads(client, 1)
            board = app.state.atm_board
            versions, body, as_of = board._held
            board._held = (("stale",), {**body, "source": "KITE_LIVE"}, as_of)   # as if computed before the close
            return (await _reads(client, 1))[0]
    after = asyncio.run(run())
    assert after["served"] == "computed" and after["source"] == "KITE_CLOSED"

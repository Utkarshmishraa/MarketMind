"""T-1670: the first Options page open after a deploy/restart of market_data took ~1.1 s because the signal model was
computed on the first read (T-1660 keeps it while the market is closed, but nothing filled it at start-up).

The app now warms the closed-market model in a background task at start-up, through the same model_for cache the
endpoints use, for the symbols the Options page opens first (atm_api.SYMBOLS at show 2; the default index NIFTY reads
decision / smart-money / confluence(range 2) with the same key). These tests fail on the old code: nothing was computed
at start-up, so the first page read computed every symbol. Start-up must not wait for the warm-up: the fake compute is
held on an event while the app starts and answers /health. SIMULATED snapshots; no Kite, no network."""
from __future__ import annotations

import asyncio
import logging
import threading

import pytest
from fastapi.testclient import TestClient

from market_data import atm_api
from market_data import signals as sg
from market_data import signals_api as api
from market_data.tests.test_signals import build_store
from market_data.tests.test_t1660_signal_cache import OPTIONS_READS


@pytest.fixture
def held_app(tmp_path, monkeypatch):
    """A closed-market app whose compute counts calls and, while `release` is unset, waits for it."""
    from market_data.api import create_app
    from market_data.chain import InsightData
    from market_data.tests.test_insight_data import FakeKite
    monkeypatch.setattr(api, "market_session", lambda now=None: {"is_market_open": False})
    computed: list[str] = []
    started, release = threading.Event(), threading.Event()
    real = sg.compute

    def held(store, symbol, *a, **k):
        computed.append(symbol.upper())
        started.set()
        assert release.wait(timeout=30), "test never released the held compute"
        return real(store, symbol, *a, **k)
    monkeypatch.setattr(sg, "compute", held)
    app = create_app(data=InsightData(FakeKite(), ttl=0), store=build_store(tmp_path, 150), record=False)
    return app, computed, started, release


def test_start_up_returns_before_the_warm_up_and_the_first_options_read_is_served_warm(held_app):
    app, computed, started, release = held_app
    with TestClient(app) as client:                      # start-up (lifespan) has returned here
        assert started.wait(timeout=10), "start-up did not begin warming the signal model"
        task = app.state.signal_warm_task

        async def done():
            return task.done()
        assert not client.portal.call(done), "start-up waited for the warm-up"
        assert client.get("/health").status_code == 200   # /health answers while the warm-up is still computing
        release.set()

        async def finished():
            return await task
        client.portal.call(finished)
        warmed = sorted(computed)
        assert warmed == sorted(atm_api.SYMBOLS), f"warm-up computed {computed}"
        for path in OPTIONS_READS:                        # the Options page's first open
            assert client.get(path).status_code == 200
        assert sorted(computed) == warmed, f"the first page read computed again: {computed[len(warmed):]}"


def test_warm_up_skips_an_open_market_and_reads_nothing(held_app, monkeypatch):
    app, computed, _started, release = held_app
    release.set()
    monkeypatch.setattr(api, "market_session", lambda now=None: {"is_market_open": True})
    assert asyncio.run(app.state.warm_signals()) == []
    assert computed == [], "an open market was warmed (its 3-second cache would expire unread; it would read Kite)"


def test_one_failing_symbol_is_logged_and_the_others_still_warm(held_app, monkeypatch, caplog):
    app, computed, _started, release = held_app
    release.set()
    held = sg.compute

    def failing(store, symbol, *a, **k):
        if symbol.upper() == "BANKNIFTY":
            raise ValueError("broken snapshot")
        return held(store, symbol, *a, **k)
    monkeypatch.setattr(sg, "compute", failing)
    with caplog.at_level(logging.WARNING, logger=api.log.name):
        done = asyncio.run(app.state.warm_signals())
    assert done == [s for s in atm_api.SYMBOLS if s != "BANKNIFTY"]
    failed = [r for r in caplog.records if getattr(r, "log_event", None) == "insight_signal_warm_failed"]
    assert failed and failed[0].log_fields == {"symbol": "BANKNIFTY", "error": "ValueError"}

def test_cold_models_for_different_symbols_do_not_compute_concurrently(monkeypatch):
    from fastapi import FastAPI

    class Data:
        def config(self, symbol):
            return {}

    class Store:
        def chain_versions(self, symbols):
            return dict.fromkeys(symbols, (0, None))

    async def exercise():
        app = FastAPI()
        entered = asyncio.Event()
        release = asyncio.Event()
        second_configured = asyncio.Event()
        builds = []

        class TrackedData(Data):
            def config(self, symbol):
                if symbol == "BANKNIFTY":
                    second_configured.set()
                return super().config(symbol)

        async def to_thread(func, *args, **kwargs):
            if func is not sg.compute:
                return func(*args, **kwargs)
            builds.append(args[1])
            if args[1] == "NIFTY":
                entered.set()
                await release.wait()
            return {}

        monkeypatch.setattr(api.asyncio, "to_thread", to_thread)
        monkeypatch.setattr(api, "market_session", lambda now=None: {"is_market_open": False})
        api.install(app, TrackedData(), Store())
        first = asyncio.create_task(app.state.signal_model("NIFTY", 2))
        await entered.wait()
        second = asyncio.create_task(app.state.signal_model("BANKNIFTY", 2))
        await second_configured.wait()
        try:
            assert builds == ["NIFTY"]
        finally:
            release.set()
            await asyncio.gather(first, second)
        assert builds == ["NIFTY", "BANKNIFTY"]

    asyncio.run(exercise())

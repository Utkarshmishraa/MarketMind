"""Perf sweep 30 Oct: /backtesting waited 3.5-8.3 s on its first families read after the night run. The service now makes
that read itself every FAMILIES_WARM_SECONDS (a stat check while nothing changed), so the page finds the kept answer.
Stand-in page build and sleep (no sleeps, no store); the switch is off in unit tests and wired into the lifespan."""
from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from orchestrator import backtest_summary as bts


class _Stop(Exception):
    pass


def test_the_warm_worker_builds_the_page_answer_each_pass_and_survives_a_failure(monkeypatch):
    builds, waits = [], []

    def page():
        builds.append(1)
        if len(builds) == 1:
            raise OSError("SIMULATED store locked")       # a failed pass is logged, the loop goes on
        return {"state": "OK"}
    monkeypatch.setattr(bts, "page_summary", page)

    async def sleep(seconds):
        waits.append(seconds)
        if len(waits) == 2:
            raise _Stop
    with pytest.raises(_Stop):
        asyncio.run(bts.families_warm_worker(sleep=sleep))
    assert builds == [1, 1] and waits == [bts.FAMILIES_WARM_SECONDS] * 2


def test_the_warm_worker_is_switched_and_spawned_by_the_app(monkeypatch):
    monkeypatch.setenv(bts.FAMILIES_WARM_ENV, "false")
    assert bts.families_warm_enabled() is False
    monkeypatch.delenv(bts.FAMILIES_WARM_ENV)
    assert bts.families_warm_enabled() is True              # default on (Docker)
    api = (Path(bts.__file__).resolve().parent / "api.py").read_text(encoding="utf-8")
    assert 'sv.spawn("backtest_families_warm"' in api and "_bts.families_warm_enabled()" in api

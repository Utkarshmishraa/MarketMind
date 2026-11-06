"""T-2984: broker has no pass of its own, so its start begins the periodic glibc trim and its stop ends it. Old code: no
trim at all, and glibc kept freed memory for the life of the process. No network, no clock."""
from __future__ import annotations

import asyncio
import threading

from fastapi import FastAPI

from shared import memory_trim
from src import app_factory


def test_the_service_start_begins_the_trim_and_its_stop_ends_it(monkeypatch):
    stops: list[threading.Event] = []
    real = memory_trim.start_periodic

    def spy(seconds, name):
        stops.append(real(seconds, name))
        return stops[-1]
    monkeypatch.setattr(memory_trim, "start_periodic", spy)

    async def run():
        async with app_factory.lifespan(FastAPI()):
            assert len(stops) == 1 and not stops[0].is_set()
    asyncio.run(run())
    assert stops[0].is_set()

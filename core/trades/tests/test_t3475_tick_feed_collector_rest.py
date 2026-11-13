"""T-3475 (owner 13 Nov 2026): after the rest cycle stopped the collector for the night, the trades tick stream still
tried it on its own back-off (T-3305: 30..300 s, forever) and logged each failure. Now the Tracker reads the one helper,
shared.collector_state, on its own calendar (personal_config.collector_resting): while the collector rests no stream is
opened and no failure is logged; the state reads "resting"; requests resume at the pre-open. A missing rest record keeps
the T-3305 behaviour. Fixed clocks, a temporary watchdog folder, a mocked engine (SIMULATED, no live service). Fails on
the old code: TickFeed had no ``rested`` and personal_config no collector_resting."""
from __future__ import annotations

import asyncio
import json
import logging
from datetime import date, datetime, time

import httpx

from shared import collector_state
from trades import live_ticks
from trades.live_ticks import RESTING_REASON, TickFeed
from trades.personal_config import collector_resting
from trades.personal_trades import IST, PersonalConfig

FRI, MON = date(2026, 10, 30), date(2026, 11, 2)


def ist(day: date, hhmm: str) -> datetime:
    return datetime.combine(day, time.fromisoformat(hhmm), IST)


def rest_folder(tmp_path, monkeypatch):
    (tmp_path / "state.json").write_text(json.dumps({"rest": {"collector_rested_session": "2026-10-30", "collector_rest_confirmed": "2026-10-30"}}),
                                         encoding="utf-8")
    monkeypatch.setenv(collector_state.STATE_DIR_ENV, str(tmp_path))
    return tmp_path


def _engine(calls: list):
    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        return httpx.Response(503)
    return httpx.MockTransport(handler)


def test_the_tracker_reads_the_rest_on_its_calendar(tmp_path, monkeypatch):
    cfg = PersonalConfig()
    monkeypatch.setenv(collector_state.STATE_DIR_ENV, str(tmp_path / "missing"))
    assert collector_resting(ist(FRI, "18:00"), cfg) is False                    # no record: today's behaviour
    rest_folder(tmp_path, monkeypatch)
    assert collector_resting(ist(FRI, "18:00"), cfg) is True
    assert collector_resting(ist(MON, "09:05"), cfg) is False                    # the pre-open


def test_no_stream_is_opened_and_nothing_logged_while_the_collector_rests(tmp_path, monkeypatch, caplog):
    rest_folder(tmp_path, monkeypatch)
    cfg, calls, clock = PersonalConfig(), [], {"now": ist(FRI, "18:00")}
    feed = TickFeed("http://collector:8005", transport=_engine(calls), retry_s=0.01,
                    resting=lambda now: True, rested=lambda now: collector_resting(now, cfg),
                    clock=lambda: clock["now"])
    feed.set_tokens({1})

    async def drive():
        task = asyncio.create_task(feed.run(lambda fresh: asyncio.sleep(0)))
        await asyncio.sleep(0.2)
        assert calls == [] and feed.state["stream"] == "resting" and feed.state["reason"] == RESTING_REASON
        clock["now"] = ist(MON, "09:05")                                        # the pre-open: asked again
        await asyncio.sleep(0.2)
        feed.stop()
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass

    with caplog.at_level(logging.INFO, logger=live_ticks.__name__):
        asyncio.run(drive())
    assert calls                                                                 # resumed after the rest
    before = [r for r in caplog.records if r.name == live_ticks.__name__]
    assert all("tick stream HTTP 503" in r.getMessage() for r in before)       # only the in-session failure

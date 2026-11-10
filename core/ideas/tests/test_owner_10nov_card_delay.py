"""Owner 10 Nov 2026 (System fixes): idea cards were recorded p50 21 s / p95 128 s after their trigger candle closed; the
record rode on the 30 s early-exit positions pass. Now a new card's own change hint wakes its recorder at once. Fails on
the old code (no recorder; the positions pass recorded the cards). A fixed clock; no network."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

from ideas.ideas import journal

IST = timezone(timedelta(hours=5, minutes=30))
CANDLE_CLOSE = datetime(2026, 11, 9, 12, 15, 0, tzinfo=IST)


class Bus:
    def __init__(self):
        self.listeners = []

    def add_listener(self, fn):
        self.listeners.append(fn)


class Store:
    mode = "LIVE"


def test_a_new_card_wakes_its_recorder_at_once_not_on_the_next_positions_pass():
    async def scenario():
        recorded = []
        clock = iter([CANDLE_CLOSE + timedelta(seconds=2), CANDLE_CLOSE + timedelta(seconds=3)])

        async def record(store, at):
            recorded.append(at)
            return 1
        bus = Bus()
        rec = journal.CardRecorder(Store(), record=record, clock=lambda: next(clock), idle_seconds=3600.0)
        rec.attach(bus, asyncio.get_running_loop())
        task = asyncio.ensure_future(rec.run())
        await asyncio.sleep(0)
        for fn in bus.listeners:   # the ideas service's change hint for the new card (writer thread)
            fn({"type": "new_idea", "ids": ["E1"]})
        for _ in range(5):
            await asyncio.sleep(0)
        bus.listeners[0]({"type": "position_changed"})   # not a card: no extra pass
        for _ in range(5):
            await asyncio.sleep(0)
        task.cancel()
        return recorded
    recorded = asyncio.run(scenario())
    assert len(recorded) == 1
    assert (recorded[0] - CANDLE_CLOSE).total_seconds() <= 10   # the options lane's 10 s target


def test_the_positions_pass_no_longer_records_cards():
    import inspect
    from ideas.ideas import early_exit
    assert "record_new_card_verdicts" not in inspect.getsource(early_exit.run_once)

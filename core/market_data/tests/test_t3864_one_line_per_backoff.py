"""T-3864 (live 17 Nov 2026: up to 13 identical 'Engine ticks read skipped: TimeoutError' lines in one millisecond, at
the minute Recorder's pass, whose chain builds each read the engine at once): the readers that were already waiting when
the engine went slow share ONE line; each is still counted (quote_counts) and the back-off is the same. SIMULATED engine,
no Kite, no network."""
import asyncio
import logging

from market_data import chain as chain_mod

try:
    from .test_t1148_stream_quotes import INFY, Kite, setup, view
except ImportError:                                                     # pragma: no cover
    from test_t1148_stream_quotes import INFY, Kite, setup, view


def test_readers_that_time_out_together_log_one_line(monkeypatch, caplog):
    data, _kite, _ = setup(monkeypatch, view({}), Kite())
    clock = [1000.0]
    monkeypatch.setattr(chain_mod.time, "monotonic", lambda: clock[0])

    async def slow(tokens, tier="C"):
        await asyncio.sleep(0)
        raise TimeoutError
    data.engine_ticks = slow

    async def twelve():
        return await asyncio.gather(*(data._stream_view([INFY + i], "V") for i in range(12)))
    with caplog.at_level(logging.INFO, logger=chain_mod.log.name):
        assert asyncio.run(twelve()) == [None] * 12
    lines = [r for r in caplog.records if "engine ticks read skipped" in r.getMessage()]
    assert len(lines) == 1                                                  # old code: 12 lines
    assert data.quote_counts["engine_slow"] == 12
    assert data._engine_down_until == clock[0] + chain_mod.ENGINE_SLOW_RETRY

    clock[0] += chain_mod.ENGINE_SLOW_RETRY + 1                             # a later slow moment: its own line
    caplog.clear()
    with caplog.at_level(logging.INFO, logger=chain_mod.log.name):
        asyncio.run(twelve())
    assert len([r for r in caplog.records if "engine ticks read skipped" in r.getMessage()]) == 1


def test_a_failure_that_lengthens_the_skip_is_said_with_its_wait(monkeypatch, caplog):
    """Review 17 Nov: a slow read (skip 5 s), then a reader already waiting fails hard (skip 30 s): the one line said 5 s
    while the engine was skipped 30 s."""
    data, _kite, _ = setup(monkeypatch, view({}), Kite())
    clock = [1000.0]
    monkeypatch.setattr(chain_mod.time, "monotonic", lambda: clock[0])
    calls = []

    async def first_slow_then_down(tokens, tier="C"):
        calls.append(tokens)
        first = len(calls) == 1
        for _ in range(1 if first else 3):      # loop turns, not seconds: monotonic is the test's fixed clock here
            await asyncio.sleep(0)
        if first:
            raise TimeoutError
        raise OSError("engine down")
    data.engine_ticks = first_slow_then_down

    async def two():
        return await asyncio.gather(data._stream_view([INFY], "V"), data._stream_view([INFY + 1], "V"))
    with caplog.at_level(logging.INFO, logger=chain_mod.log.name):
        assert asyncio.run(two()) == [None, None]
    lines = [r.getMessage() for r in caplog.records if "engine ticks read skipped" in r.getMessage()]
    assert data._engine_down_until == clock[0] + chain_mod.ENGINE_RETRY
    assert len(lines) == 2 and lines[-1].endswith(f"(stream skipped {chain_mod.ENGINE_RETRY:.0f} s)")   # old: 1, "5 s"

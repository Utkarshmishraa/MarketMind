"""E-005 (audit C1): a mid-session DROP of the cumulative day volume is a feed glitch, never a day-sized delta."""
import logging
from datetime import datetime, timezone

from signal_engine.bars import BarBuilder, IST
from signal_engine.types import Tick

UTC = timezone.utc


def at(h, m, s=0, day=6):
    return datetime(2026, 10, day, h, m, s, tzinfo=IST)


def tk(ts, cum, ltp=100.0):
    return Tick(token=1, symbol="X", ts_exchange=ts.astimezone(UTC), ts_recv=ts.astimezone(UTC), ltp=ltp,
                volume_cum=cum, ltq=None, prev_close=None)


def run(bb, ticks):
    out = []
    for t in ticks:
        out += bb.on_tick(t)
    return out


def test_mid_session_drop_gives_zero_delta_and_keeps_baseline():
    bb = BarBuilder("X")
    out = run(bb, [tk(at(10, 0, 5), 1_000_000), tk(at(10, 0, 30), 1_000_500),
                   tk(at(10, 1, 5), 20),            # glitch: cumulative goes DOWN mid-session
                   tk(at(10, 1, 30), 1_000_700),    # recovers: delta vs the kept baseline 1_000_500
                   tk(at(10, 2, 5), 1_000_800)])
    assert [b.v for b in out] == [500, 200]         # old code: 20 + 1_000_680 -> a day-sized spike
    assert bb.volume_glitches == 1 and bb.volume_resets == 1


def test_delta_never_exceeds_the_cumulative_jump():
    bb = BarBuilder("X")
    cums = [5000, 5100, 4000, 5150, 3000, 3500, 5300, 5400]
    out = run(bb, [tk(at(11, i, 10), c) for i, c in enumerate(cums)] + [tk(at(11, 30), 5400)])
    high = max(cums)
    assert sum(b.v for b in out) <= high - cums[0]
    assert max(b.v for b in out) <= 200
    assert bb.volume_glitches == 3


def test_glitch_is_logged(caplog):
    bb = BarBuilder("X")
    with caplog.at_level(logging.INFO, logger="signal_engine.bars"):
        run(bb, [tk(at(10, 0, 5), 900), tk(at(10, 0, 30), 10)])
    assert any(getattr(r, "log_event", None) == "volume_glitch" for r in caplog.records)


def test_reset_on_first_tick_of_a_new_session_still_works():
    bb = BarBuilder("X")
    run(bb, [tk(at(15, 0, 5, day=6), 9_000_000), tk(at(15, 0, 30, day=6), 9_000_100)])
    bb.flush(at(15, 2, day=6))
    # next day: the pre-open tick is a genuine reset; T-2068: the day starts at 0, so the first bar holds the whole
    # day volume of its first tick (opening auction match included), not 3400 - 3000
    assert bb.on_tick(tk(at(9, 8, day=7), 3000)) == []
    bb.on_tick(tk(at(9, 15, 5, day=7), 3400))
    out = bb.flush(at(9, 16, 5, day=7))
    assert [b.v for b in out] == [3400]
    assert bb.volume_glitches == 0 and bb.volume_resets == 1


def test_new_day_without_pre_open_uses_new_cumulative_as_delta():
    bb = BarBuilder("X")
    run(bb, [tk(at(15, 0, 5, day=6), 9_000_000), tk(at(15, 0, 30, day=6), 9_000_100)])
    bb.flush(at(15, 2, day=6))
    bb.on_tick(tk(at(9, 15, 5, day=7), 700))
    out = bb.flush(at(9, 16, 5, day=7))
    assert [b.v for b in out] == [700]              # design 3.5: reset -> baseline 0
    assert bb.volume_glitches == 0

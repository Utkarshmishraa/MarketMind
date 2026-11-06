"""T-3000: the first bar of the day follows Kite's minute candle: it opens at the last pre-open tick's price (the auction
price) and the last pre-open quantity stays out of its volume (evidence and rule: the comment in bars.py). Every other
bar is untouched. The session's open comes from the schedule. Simulated ticks on a fixed date."""
from datetime import date, datetime, time as dtime, timedelta, timezone

from collector import bars
from collector.bars import BarBuilder, IST, session_window
from collector.types import Tick

UTC = timezone.utc
DAY = date(2026, 10, 6)                      # a regular session of the closing-auction era (SIMULATED ticks)
OPENS, _ = session_window(DAY)


def at(plus_s=0, day=DAY):
    return datetime.combine(day, OPENS, IST) + timedelta(seconds=plus_s)


def tk(ts, ltp, cum):
    return Tick(token=1, symbol="X", ts_exchange=ts.astimezone(UTC), ts_recv=ts.astimezone(UTC), ltp=ltp,
                volume_cum=cum, ltq=None, prev_close=None)


def run(bb, ticks):
    out = []
    for t in ticks:
        out += bb.on_tick(t)
    return out


def test_first_bar_opens_at_the_auction_price_without_the_auction_quantity():
    bb = BarBuilder("X")
    out = run(bb, [tk(at(-400), 99.0, 300), tk(at(-300), 98.0, 200), tk(at(-10), 100.0, 5000),   # the last one counts
                   tk(at(1), 101.0, 5100), tk(at(30), 102.0, 5400), tk(at(61), 103.0, 5500)])
    assert [(b.o, b.h, b.l, b.c, b.v) for b in out] == [(100.0, 102.0, 100.0, 102.0, 400)]    # old: open 101, volume 5400
    assert bb.volume_glitches == 0 and bb.out_of_session == 3


def test_auction_price_above_every_trade_is_the_bars_high():
    out = run(BarBuilder("X"), [tk(at(-10), 110.0, 5000), tk(at(1), 101.0, 5100), tk(at(61), 103.0, 5500)])
    assert [(b.o, b.h, b.l) for b in out] == [(110.0, 110.0, 101.0)]


def test_out_of_order_first_minute_tick_never_replaces_the_auction_open():
    out = run(BarBuilder("X"), [tk(at(-10), 100.0, 5000), tk(at(5), 101.0, 5100), tk(at(2), 99.0, 5050),
                                tk(at(61), 103.0, 5500)])
    assert out[0].o == 100.0 and out[0].l == 99.0


def test_no_matched_quantity_means_no_auction_open():
    # no auction trade: the pre-open tick repeats the previous close with day volume 0; the first trade opens the bar
    out = run(BarBuilder("X"), [tk(at(-10), 90.0, 0), tk(at(1), 101.0, 100), tk(at(61), 103.0, 150)])
    assert [(b.o, b.l, b.v) for b in out] == [(101.0, 101.0, 100)]


def test_index_without_volume_opens_at_its_last_pre_open_value():
    out = run(BarBuilder("X"), [tk(at(-10), 23800.0, None), tk(at(1), 23850.0, None), tk(at(61), 23860.0, None)])
    assert [(b.o, b.h, b.l, b.v) for b in out] == [(23800.0, 23850.0, 23800.0, 0)]


def test_a_quantity_above_the_first_day_volume_was_indicative_and_the_day_starts_at_zero():
    bb = BarBuilder("X")
    out = run(bb, [tk(at(-10), 100.0, 9000), tk(at(1), 101.0, 300), tk(at(30), 102.0, 400), tk(at(61), 103.0, 500)])
    assert [b.v for b in out] == [400] and bb.volume_glitches == 0              # a kept baseline: 0 volume until 9000


def test_late_pre_open_tick_after_the_first_continuous_tick_changes_nothing():
    bb = BarBuilder("X")
    out = run(bb, [tk(at(-10), 100.0, 5000), tk(at(1), 101.0, 5100), tk(at(-1), 95.0, 1000), tk(at(61), 103.0, 5300)])
    assert [(b.o, b.l, b.v) for b in out] == [(100.0, 100.0, 100)]
    assert out[0].v + bb._open.v == 300                                        # the next bar's delta is off 5100, not 1000


def test_first_tick_after_the_open_minute_keeps_its_own_open_and_the_baseline():
    # a minute without trades has no bar; the auction price is not carried into a later minute
    out = run(BarBuilder("X"), [tk(at(-10), 100.0, 5000), tk(at(125), 104.0, 5100), tk(at(185), 105.0, 5200)])
    assert [(b.ts_open, b.o, b.v) for b in out] == [(at(120), 104.0, 100)]


def test_yesterdays_pre_open_tick_is_never_todays_open():
    nxt = DAY + timedelta(days=1)
    bb = BarBuilder("X")
    run(bb, [tk(at(-10), 100.0, 5000)])                                         # the stream then lost the day
    out = run(bb, [tk(at(1, nxt), 101.0, 700), tk(at(61, nxt), 103.0, 800)])
    assert [(b.o, b.v) for b in out] == [(101.0, 700)]


def test_replaying_the_same_ticks_after_a_restart_builds_the_same_bars():
    ticks = [tk(at(-400), 98.0, 300), tk(at(-10), 100.0, 5000), tk(at(1), 101.0, 5100), tk(at(61), 103.0, 5500),
             tk(at(121), 104.0, 5600)]
    assert run(BarBuilder("X"), ticks) == run(BarBuilder("X"), ticks)


def test_the_open_minute_is_the_schedules():
    class Era:                                                                  # SIMULATED era opening 09:20
        def window(self, day, segment):
            return dtime(9, 20), dtime(15, 30)

    bars.use_schedule(Era())
    try:
        t = lambda m, s: datetime.combine(DAY, dtime(9, m, s), IST)
        out = run(BarBuilder("X"), [tk(t(19, 50), 100.0, 5000), tk(t(20, 1), 101.0, 5100), tk(t(21, 1), 103.0, 5200)])
        assert [(b.ts_open.time(), b.o, b.v) for b in out] == [(dtime(9, 20), 100.0, 100)]
    finally:
        bars.use_schedule(None)

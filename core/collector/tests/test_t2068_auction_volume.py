"""T-2068: call-auction ticks (pre-open, closing auction) carry indicative quantities (NSE/CMTR/73362 sec. 6.1-6.2),
so they are never a high-water mark and never read as feed glitches. Closing-auction quantity is in no continuous bar;
the opening auction's quantity stays out of the first bar since T-3000 (test_t3000_first_bar_contract.py). Every phase
boundary is the session schedule's (bars.session_window), never a literal. Simulated ticks on a fixed date."""
from datetime import date, datetime, time as dtime, timedelta, timezone

from collector import bars
from collector.bars import BarBuilder, IST, session_window
from collector.types import Tick

UTC = timezone.utc
DAY = date(2026, 10, 6)                      # a regular session of the closing-auction era (SIMULATED ticks)


def at(day, t, plus_s=0):
    return datetime.combine(day, t, IST) + timedelta(seconds=plus_s)


def tk(ts, cum, ltp=100.0):
    return Tick(token=1, symbol="X", ts_exchange=ts.astimezone(UTC), ts_recv=ts.astimezone(UTC), ltp=ltp,
                volume_cum=cum, ltq=None, prev_close=None)


def run(bb, ticks):
    out = []
    for t in ticks:
        out += bb.on_tick(t)
    return out


def test_pre_open_indicative_quantities_are_not_glitches_and_only_the_last_one_is_the_baseline():
    opens, _ = session_window(DAY)
    bb = BarBuilder("X")
    # indicative tradable quantity rises and falls while orders are collected (old: 2 glitches, baseline 6000)
    pre = [tk(at(DAY, opens, -900 + 60 * i), c) for i, c in enumerate([5000, 3000, 6000, 2500])]
    out = run(bb, pre + [tk(at(DAY, opens, 1), 7000), tk(at(DAY, opens, 40), 7200), tk(at(DAY, opens, 61), 7300)])
    assert bb.volume_glitches == 0
    assert [(b.ts_open, b.v) for b in out] == [(at(DAY, opens), 4700)]   # 7200 - 2500; a high-water mark: 1200
    assert bb.out_of_session == 4


def test_closing_auction_ticks_never_glitch_and_stay_out_of_the_last_bar():
    opens, closes = session_window(DAY)
    last = at(DAY, closes, -60)
    bb = BarBuilder("X")
    out = run(bb, [tk(last, 1_112_000), tk(last + timedelta(seconds=30), 1_112_179),
                   # closing auction: indicative quantity, then a higher matched figure (LT on 26 Oct)
                   tk(at(DAY, closes, 5), 32_017), tk(at(DAY, closes, 600), 1_150_000)])
    out += bb.flush(at(DAY, closes, 700))
    assert bb.volume_glitches == 0                                       # old: 1 (1,112,179 -> 32,017)
    assert [(b.ts_open, b.v) for b in out] == [(last, 179)]
    nxt = DAY + timedelta(days=1)
    nopen, _ = session_window(nxt)
    out = run(bb, [tk(at(nxt, nopen, -300), 900), tk(at(nxt, nopen, 2), 1500), tk(at(nxt, nopen, 61), 1600)])
    assert [b.v for b in out] == [600] and bb.volume_glitches == 0
    assert bb.volume_resets == 1                                         # one day reset, from the pre-open tick


def test_a_late_continuous_tick_after_an_auction_tick_keeps_its_volume():
    _, closes = session_window(DAY)
    last = at(DAY, closes, -60)
    bb = BarBuilder("X")
    run(bb, [tk(last, 1000), tk(at(DAY, closes, 3), 1_500_000)])        # auction tick: baseline not advanced
    run(bb, [tk(last + timedelta(seconds=50), 1100)])                    # arrives after it, same open minute
    out = bb.flush(at(DAY, closes, 60))
    assert [b.v for b in out] == [100] and bb.volume_glitches == 0      # old: glitch, 0


def test_the_pre_open_boundary_is_the_schedules_open():
    class Era:                                                           # SIMULATED era opening 09:20
        def window(self, day, segment):
            return dtime(9, 20), dtime(15, 30)

    bars.use_schedule(Era())
    try:
        bb = BarBuilder("X")
        out = run(bb, [tk(at(DAY, dtime(9, 17)), 4000), tk(at(DAY, dtime(9, 19)), 3500),
                       tk(at(DAY, dtime(9, 20), 1), 5000), tk(at(DAY, dtime(9, 21), 1), 5100)])
        assert [(b.ts_open.time(), b.v) for b in out] == [(dtime(9, 20), 1500)]
        assert bb.volume_glitches == 0
    finally:
        bars.use_schedule(None)

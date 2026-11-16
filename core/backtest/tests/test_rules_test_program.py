"""Rules test program (research runner): the pure trigger and grading pieces on fixed synthetic bars."""
from datetime import date, datetime, timedelta, timezone

from backtest.tools import rules_test_program as rtp

IST = timezone(timedelta(hours=5, minutes=30))


class B:
    def __init__(self, ts, o, h, l, c):
        self.ts, self.open, self.high, self.low, self.close, self.volume = ts, o, h, l, c, 0


def day_of(d: date, closes: list[float], prev=(100.0, 90.0, 95.0)) -> rtp.Day:
    opened = datetime(d.year, d.month, d.day, 9, 15, tzinfo=IST)
    m1 = []
    for k, c in enumerate(closes):
        for j in range(5):
            m1.append(B(opened + timedelta(minutes=5 * k + j), c, c + 0.1, c - 0.1, c))
    return rtp.Day(d, opened, m1, rtp.five_minute(m1, opened), prev, 1, opened.replace(hour=15, minute=30))


def _old_five_minute(m1, opened):
    """The runner's own grouping before it called the one resampler (kept here as the reference)."""
    from collections import defaultdict
    buckets = defaultdict(list)
    for b in m1:
        buckets[int((b.ts - opened).total_seconds() // 300)].append(b)
    out = []
    for k in sorted(buckets):
        g = sorted(buckets[k], key=lambda b: b.ts)
        if len(g) != 5 or k < 0:
            continue
        out.append(rtp.Candle(opened + k * rtp.STEP, g[0].open, max(b.high for b in g), min(b.low for b in g), g[-1].close,
                              sum(float(b.volume or 0) for b in g)))
    return out


def test_close_comes_from_the_session_owner_and_an_unknown_day_is_skipped():
    def bars(d):
        o = datetime(d.year, d.month, d.day, 9, 15, tzinfo=IST)
        return [B(o + timedelta(minutes=i), 1, 1, 1, 1) for i in range(375)]
    known, sunday = date(2023, 1, 2), date(2023, 1, 1)
    rtp.UNKNOWN_DAYS.clear()
    days = rtp.build_days(bars(sunday) + bars(known), {known.isoformat(), sunday.isoformat()})
    assert [d.day for d in days] == [known] and rtp.UNKNOWN_DAYS == [sunday.isoformat()]
    assert days[0].close.strftime("%H:%M") == "15:30"


def test_five_minute_uses_the_one_resampler_with_the_old_result():
    opened = datetime(2023, 1, 2, 9, 15, tzinfo=IST)
    m1 = [B(opened - timedelta(minutes=2), 1, 2, 0.5, 1.5)]                      # a pre-open bar
    m1 += [B(opened + timedelta(minutes=i), 10 + i, 11 + i, 9 + i, 10.5 + i) for i in range(5)]   # whole bucket
    m1 += [B(opened + timedelta(minutes=i), 20 + i, 21 + i, 19 + i, 20.5 + i) for i in (5, 6, 8, 9)]  # gap at 09:22
    m1 += [B(opened + timedelta(minutes=i), 30 + i, 31 + i, 29 + i, 30.5 + i) for i in range(10, 15)]  # whole bucket
    m1 += [B(opened + timedelta(minutes=i), 40 + i, 41 + i, 39 + i, 40.5 + i) for i in (15, 16)]  # short last bucket
    for b in m1:
        b.volume = 7
    new = rtp.five_minute(list(reversed(m1)), opened)
    assert new == _old_five_minute(m1, opened)
    assert [c.at.strftime("%H:%M") for c in new] == ["09:15", "09:25"]


def test_five_minute_drops_an_incomplete_bucket():
    opened = datetime(2023, 1, 2, 9, 15, tzinfo=IST)
    m1 = [B(opened + timedelta(minutes=i), 1, 1, 1, 1) for i in range(9)]   # one whole bucket, one with 4 minutes
    c5 = rtp.five_minute(m1, opened)
    assert len(c5) == 1 and c5[0].at == opened


def test_level_alone_fires_once_per_side_on_the_first_close_beyond():
    d = day_of(date(2023, 1, 2), [95, 96, 101, 102, 89, 88] + [95] * 60)
    sigs = rtp.level_signals([d], "NIFTY", None, None, {}, None, "L1_ALONE", router=False)
    sides = {(s.side, s.close_at.time().strftime("%H:%M"), s.invalidation) for s in sigs}
    assert sides == {("CE", "09:30", 100.0), ("PE", "09:40", 90.0)}


def test_no_trigger_after_the_last_trigger_time():
    closes = [95] * 72 + [101]           # the 73rd candle closes at 15:20, after 15:15
    d = day_of(date(2023, 1, 2), closes)
    assert rtp.level_signals([d], "NIFTY", None, None, {}, None, "L1_ALONE", router=False) == []


def test_votes_count_adx_with_the_di_side_and_ema_and_market():
    t = {"adx": 25, "plus_di": 30, "minus_di": 15, "ema_gap": 2.0}
    assert rtp.votes("CE", t, 0.3, 20, 10) == {"adx": True, "ema": True, "market": True}
    assert rtp.votes("PE", t, 0.3, 20, 10) == {"adx": False, "ema": False, "market": False}


def test_gap_go_and_fade_take_opposite_sides():
    d = day_of(date(2023, 1, 2), [96, 96.5, 96.2, 97, 95] + [95.5] * 60, prev=(100, 90, 95.0))
    go = rtp.gap_rules([d], "NIFTY", True, "GO")
    fade = rtp.gap_rules([d], "NIFTY", False, "FADE")
    assert [s.side for s in go] == ["CE"] and [s.side for s in fade] == ["PE"]


def test_grade_bars():
    assert rtp.grade(20, 20, 100, 5, True, 10) == "NOT ENOUGH DATA"
    assert rtp.grade(100, 80, 100, 3.5, True, 10) == "PROVEN"
    assert rtp.grade(100, 80, 100, 3.5, True, -5) == "SMALL EDGE"
    assert rtp.grade(100, 80, 100, 1.0, True, 10) == "NO EDGE"


class P:
    def __init__(self, o, h, l, c):
        self.open, self.high, self.low, self.close = o, h, l, c


def test_thirds_ladder_moves_the_stop_up_the_ladder():
    # entry 100, stop 80 (R 20): T1 120, T2 130, T3 146.6; after T1 the stop is at cost, after T2 at T1
    bars = [P(100, 121, 99, 118), P(118, 131, 117, 125), P(125, 126, 119, 119)]
    f = rtp.walk_legs(bars, 100.0, 100.0, 80.0, 0.0, [(1, 1.0), (1, 1.5), (1, 2.33)], "ladder")
    assert [(round(px, 2), what) for _, px, what in f] == [(120.0, "TARGET"), (130.0, "TARGET"), (119.95, "STOP_AT_COST")]


def test_near_miss_moves_the_stop_to_cost():
    bars = [P(100, 119.5, 99, 110), P(110, 111, 99.5, 100)]
    f = rtp.walk_legs(bars, 100.0, 100.0, 80.0, 0.0, [(1, 1.0)], "none", near_miss=True)
    assert f[0][2] == "STOP_AT_COST"
    plain = rtp.walk_legs(bars, 100.0, 100.0, 80.0, 0.0, [(1, 1.0)], "none")
    assert plain[0][2] == "TIME"


def test_day_high_break_needs_two_closes():
    d = day_of(date(2023, 1, 2), [95, 95.5, 95.2, 95.4, 96, 96.2] + [95] * 60)
    sigs = rtp.day_hl_sustain([d], "NIFTY", "N8")
    assert [(s.side, s.close_at.strftime("%H:%M")) for s in sigs] == [("CE", "09:45")]


def test_min_hold_time_stop_and_early_exit():
    bars = [P(100, 121, 99, 110), P(110, 112, 95, 100), P(100, 101, 90, 92)]
    assert rtp.walk_legs(bars, 100.0, 100.0, 80.0, 0.0, [(1, 1.0)], "none")[0][2] == "TARGET"
    assert rtp.walk_legs(bars, 100.0, 100.0, 80.0, 0.0, [(1, 1.0)], "none", min_hold=2)[0][2] == "TIME"
    assert rtp.walk_legs(bars, 100.0, 100.0, 80.0, 0.0, [(1, None)], "none", max_bars=2)[0][1:] == (99.95, "TIME_STOP")
    early = rtp.walk_legs(bars, 100.0, 100.0, 80.0, 0.0, [(1, None)], "none", adverse=(3, 0.25))
    assert early[0][2] == "EARLY_EXIT" and round(early[0][1], 2) == 99.95


def test_add_to_winner_moves_the_stop_to_the_first_entry():
    bars = [P(100, 111, 99, 110), P(110, 112, 99, 100)]
    legs, added = rtp.add_winner(bars, 100.0, 80.0, 0.0, 0.5)
    assert added and [round(e, 2) for e, _, _ in legs] == [100.05, 110.05] and legs[0][2] == "STOP"

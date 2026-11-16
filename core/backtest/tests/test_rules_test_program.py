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
    return rtp.Day(d, opened, m1, rtp.five_minute(m1, opened), prev)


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

"""Synthetic staged premium bars: completed 5m means all five closed minutes."""
from datetime import datetime, timedelta

from orchestrator.ideas.series import Bar, IST
from orchestrator.ideas.staged import _five_minute_highs


def minutes(n):
    start = datetime(2026, 10, 14, 9, 15, tzinfo=IST)
    return [Bar(start + timedelta(minutes=i), 100+i, 101+i, 99+i, 100+i, 10) for i in range(n)]


def test_complete_bucket_has_independent_expected_extremes():
    assert _five_minute_highs(minutes(5)) == [(datetime(2026, 10, 14, 9, 20, tzinfo=IST), 105, 99)]


def test_missing_middle_minute_is_not_completed():
    bars = minutes(5)
    del bars[2]
    assert _five_minute_highs(bars) == []


def test_duplicate_cannot_fill_missing_minute():
    bars = minutes(5)
    del bars[2]
    bars.append(bars[1])
    assert _five_minute_highs(bars) == []


def test_later_bucket_does_not_complete_partial_earlier_bucket():
    bars = minutes(10)
    del bars[3:5]
    assert _five_minute_highs(bars) == [(datetime(2026, 10, 14, 9, 25, tzinfo=IST), 110, 104)]

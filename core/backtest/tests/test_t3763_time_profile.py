"""T-3763: volume and range profile by time of day and the unusual-bar flag (shared.contracts.time_profile). Hand-counted
fixtures on mocked 5-minute bars; no store, no clock. The old code had no volume-by-time-of-day profile."""
from __future__ import annotations

from datetime import date, datetime, timedelta

import pytest

from shared.contracts import time_profile as tp
from shared.contracts.bar import Bar
from shared.session import IST


def weekdays(n, start=date(2026, 7, 1)):
    out, d = [], start
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d += timedelta(days=1)
    return out


def bar(day, minute, volume, high, low):
    ts = datetime(day.year, day.month, day.day, 9, 15, tzinfo=IST) + timedelta(minutes=minute)
    return Bar(ts, low, high, low, high, volume)


def test_quantile_is_the_linear_percentile():
    assert tp.quantile([1, 2, 3, 4, 5], 50) == 3 and tp.quantile([1, 2, 3, 4, 5], 95) == pytest.approx(4.8)
    assert tp.quantile([10.0], 98) == 10.0 and tp.quantile([], 50) is None


def test_the_bucket_is_minutes_after_the_sessions_open_in_fives():
    d = date(2026, 11, 2)
    assert tp.bucket_of(bar(d, 0, 1, 2, 1).ts) == 0 and tp.bucket_of(bar(d, 4, 1, 2, 1).ts) == 0
    assert tp.bucket_of(bar(d, 5, 1, 2, 1).ts) == 1 and tp.bucket_of(bar(d, 60, 1, 2, 1).ts) == 12
    assert tp.bucket_of(datetime(2026, 11, 2, 9, 0, tzinfo=IST)) is None        # before the open


def sessions_with(n, volume_of, range_of):
    """{day: day_buckets} for n sessions with one bar at bucket 12 (10:15) each."""
    out = {}
    for k, d in enumerate(weekdays(n)):
        out[d.isoformat()] = tp.day_buckets([bar(d, 60, volume_of(k), 100.0 * (1 + range_of(k) / 100.0), 100.0)])
    return out


def test_the_profile_uses_only_sessions_before_the_day_and_the_last_window():
    days = weekdays(70)
    s = sessions_with(70, lambda k: 1000 + k, lambda k: 0.5)
    prof = tp.profile(s, days[69])                      # as of the 70th day: sessions 0-68 are before it
    w20, w60 = prof["windows"][20][12], prof["windows"][60][12]
    assert w20["sessions"] == 20 and w60["sessions"] == 60
    assert w20["volume"]["p50"] == pytest.approx(1000 + 58.5)     # sessions 49..68: volumes 1049..1068, median 1058.5
    assert w60["volume"]["p50"] == pytest.approx(1000 + 38.5)     # sessions 9..68
    assert w20["range_pct"]["p95"] == pytest.approx(0.5) and prof["label"].startswith("RESEARCH / UNCALIBRATED")
    same = tp.profile({**s, days[69].isoformat(): tp.day_buckets([bar(days[69], 60, 9e9, 500.0, 100.0)])}, days[69])
    assert same["windows"][20][12] == w20               # the asked day's own bar never moves its profile


def test_a_bucket_with_under_twenty_sessions_says_not_enough_data_and_flags_nothing():
    days = weekdays(19)
    prof = tp.profile(sessions_with(19, lambda k: 1000, lambda k: 0.5), date(2026, 12, 1))
    assert prof["windows"][20][12]["state"] == tp.NOT_ENOUGH and prof["windows"][20][12]["volume"] is None
    got = tp.unusual(prof, 12, {"volume": 1e9, "range_pct": 50.0})
    assert got == [{"flag": None, "state": tp.NOT_ENOUGH, "sessions": 19}]
    assert tp.unusual(prof, 40, {"volume": 1, "range_pct": 1})[0]["sessions"] == 0     # a bucket never seen


def test_unusual_is_above_the_audiences_percentile_for_volume_and_range_separately():
    s = sessions_with(40, lambda k: 1000 + k * 10, lambda k: 0.4 + 0.01 * k)
    prof = tp.profile(s, date(2026, 12, 1))
    row = prof["windows"][20][12]
    vol95, vol98 = row["volume"]["p95"], row["volume"]["p98"]
    flags = tp.unusual(prof, 12, {"volume": vol95 + 1, "range_pct": 0.1}, "watch")
    assert [f["flag"] for f in flags] == ["VOLUME_UNUSUAL"] and flags[0]["above"] == "p95"
    assert tp.unusual(prof, 12, {"volume": vol95 + 1, "range_pct": 0.1}, "market") == []   # 98th for the market: not enough
    assert [f["flag"] for f in tp.unusual(prof, 12, {"volume": vol98 + 1, "range_pct": row["range_pct"]["p98"] + 0.1}, "market")] \
        == ["VOLUME_UNUSUAL", "RANGE_UNUSUAL"]
    assert tp.unusual(prof, 12, {"volume": vol95, "range_pct": row["range_pct"]["p95"]}, "watch") == []   # at the edge is not above it


def test_an_index_has_no_volume_only_its_range_is_judged():
    d = weekdays(40)
    s = {x.isoformat(): tp.day_buckets([bar(x, 60, 0, 100.0 * (1 + (0.3 + 0.01 * k) / 100), 100.0)]) for k, x in enumerate(d)}
    prof = tp.profile(s, date(2026, 12, 1))
    assert prof["windows"][20][12]["volume"] is None
    flags = tp.unusual(prof, 12, {"volume": None, "range_pct": 5.0}, "watch")
    assert [f["flag"] for f in flags] == ["RANGE_UNUSUAL"]


def test_the_move_is_the_range_of_the_30_minutes_from_the_bucket_and_needs_all_its_bars():
    d = weekdays(40)
    s = {x.isoformat(): tp.day_buckets([bar(x, 60 + 5 * i, 1, 100.0 + i, 100.0) for i in range(6)]) for x in d}
    prof = tp.profile(s, date(2026, 12, 1))["windows"][20]
    assert prof[12]["move_pct"] == {"p50": 5.0, "p70": 5.0}
    assert prof[13]["move_pct"] is None          # five bars follow: the 30 minutes are not whole

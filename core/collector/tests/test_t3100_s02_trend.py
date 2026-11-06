"""T-3100 (owner 6 Nov 2026, "why many says ... watch only"): S02_TREND_PULLBACK recorded 0 decisions in 16 live sessions
while S01 and S03 recorded thousands: its 15-minute trend reads EMA21 and EMA44, and the live series computed only EMA200,
so the rule returned None on every bar. Fails on the old code: the live series' snapshot had ema21 and ema44 None.
Fixture bars, no Kite, no store."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from collector import bars, indicators, service
from collector.tests.test_service import make_engine
from collector.types import Bar

IST = timezone(timedelta(hours=5, minutes=30))
DAY = date(2026, 10, 20)


def test_the_live_15_minute_series_gives_s02_its_trend(tmp_path):
    engine, *_ = make_engine(tmp_path, [datetime(2026, 10, 20, 15, 30, tzinfo=IST)])
    engine._mods = {"bars": bars, "indicators": indicators}
    series = engine._build_series("AAA", [], [], DAY, None)
    start = datetime(2026, 10, 20, 9, 15, tzinfo=IST)
    for i in range(60):
        snapshot = series.ind15.push(Bar("AAA", "15m", start + timedelta(minutes=15 * i), 100.0, 100.5, 99.5, 100.2, 1000, "HIST"))
    assert snapshot.ema21 is not None and snapshot.ema44 is not None


def test_the_warm_up_of_the_series_stays_the_ema200_one():
    assert indicators.IndicatorSeries("15m", service.FIFTEEN_MIN_EMAS).warm_bars == indicators.IndicatorSeries("15m", (200,)).warm_bars

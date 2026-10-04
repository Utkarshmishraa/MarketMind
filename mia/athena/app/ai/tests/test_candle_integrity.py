import sys
from pathlib import Path
from datetime import date, timedelta

REPO_ROOT = Path(__file__).resolve().parents[3]
AI_APP_ROOT = Path(__file__).resolve().parents[1]
for candidate in (REPO_ROOT, AI_APP_ROOT):
    if str(candidate) not in sys.path:
        sys.path.insert(0, str(candidate))

from src.services.data_fetcher import check_candle_integrity, _count_expected_bars


def _make_candle(d: date, o=100.0, h=105.0, lo=99.0, c=102.0, vol=10000):
    return {"date": d.isoformat(), "open": o, "high": h, "low": lo, "close": c, "volume": vol}


def _weekday_series(start: date, days: int) -> list[dict]:
    """Build a gapless weekday (Mon–Fri) candle series."""
    candles = []
    d = start
    while len(candles) < days:
        if d.weekday() < 5:
            candles.append(_make_candle(d))
        d += timedelta(days=1)
    return candles


class TestCheckCandleIntegrity:
    def test_empty_returns_zero_quality(self):
        report = check_candle_integrity([])
        assert report["quality"] == 0
        assert report["bars"] == 0

    def test_clean_series_scores_high(self):
        start = date(2025, 1, 6)  # Monday
        candles = _weekday_series(start, 50)
        report = check_candle_integrity(candles)
        assert report["quality"] >= 80
        assert report["duplicates"] == 0
        assert report["ohlcViolations"] == 0
        assert report["orderingOk"] is True

    def test_duplicate_dates_detected(self):
        start = date(2025, 1, 6)
        candles = _weekday_series(start, 20)
        # Insert a duplicate
        candles.append(_make_candle(date(2025, 1, 7)))
        report = check_candle_integrity(candles)
        assert report["duplicates"] >= 1
        assert report["quality"] < 100

    def test_ordering_violation_detected(self):
        start = date(2025, 1, 6)
        candles = _weekday_series(start, 10)
        candles[0], candles[5] = candles[5], candles[0]  # swap two rows
        report = check_candle_integrity(candles)
        assert report["orderingOk"] is False
        assert report["quality"] <= 80

    def test_ohlcv_violation_detected(self):
        start = date(2025, 1, 6)
        candles = _weekday_series(start, 10)
        # high < low — should be caught
        candles[3] = {**candles[3], "high": 50.0, "low": 200.0}
        report = check_candle_integrity(candles)
        assert report["ohlcViolations"] >= 1
        assert report["quality"] < 100

    def test_stale_series_penalised(self):
        # Series that ended 10 days ago
        end = date.today() - timedelta(days=10)
        start = end - timedelta(days=60)
        candles = _weekday_series(start, 40)
        report = check_candle_integrity(candles)
        assert (report.get("stalenessDays") or 0) >= 10
        assert report["quality"] < 100

    def test_gap_detection(self):
        start = date(2025, 1, 6)
        candles = _weekday_series(start, 50)
        # Remove 10 candles from the middle to create gaps
        candles = candles[:20] + candles[30:]
        report = check_candle_integrity(candles)
        assert report["gapDays"] > 0

    def test_count_expected_bars_workweek(self):
        # A 5-weekday week should have 5 expected bars (minus rounding for holidays)
        start = date(2025, 1, 6)   # Monday
        end = date(2025, 1, 10)    # Friday
        expected = _count_expected_bars(start, end)
        assert expected == 5

    def test_findings_ok_when_clean(self):
        start = date(2025, 6, 2)  # Monday
        candles = _weekday_series(start, 30)
        report = check_candle_integrity(candles)
        # Allow stale penalty but no structural issues
        assert report["duplicates"] == 0
        assert report["ohlcViolations"] == 0
        assert report["orderingOk"] is True

"""T-495: India VIX context on each card (annotation only, never a gate). SIMULATED bars, fixed clock."""
from __future__ import annotations

from datetime import date, datetime, timedelta

from orchestrator.ideas import vix_context as vc
from orchestrator.ideas.series import IST, Bar


def series(closes, last=date(2026, 10, 14)):
    first = last - timedelta(days=len(closes) - 1)
    return [Bar(datetime.combine(first + timedelta(days=i), datetime.min.time(), IST), c, c, c, c, 0)
            for i, c in enumerate(closes)]


NOW = datetime(2026, 10, 15, 10, 0, tzinfo=IST)


def test_level_change_and_one_year_percentile():
    closes = [10.0 + (i % 10) for i in range(300)] + [14.0, 15.4]      # last close 15.4, prior 14.0
    out = vc.vix_context(series(closes), NOW)
    assert out["state"] == "OK" and out["close"] == 15.4 and out["session"] == "2026-10-14"
    assert out["change_pct"] == 10.0 and out["n"] == vc.PERCENTILE_SESSIONS
    window = closes[-vc.PERCENTILE_SESSIONS:]
    assert out["percentile_1y"] == round(100 * sum(c <= 15.4 for c in window) / len(window), 1)
    assert "context only" in out["label"] and "previous completed session" in out["basis"]


def test_unknown_is_never_a_number():
    empty = vc.vix_context([], NOW)
    assert empty["state"] == "UNAVAILABLE" and empty["percentile_1y"] is None and "no India VIX history" in empty["reason"]
    short = vc.vix_context(series([13.0] * 20), NOW)
    assert short["state"] == "UNAVAILABLE" and short["percentile_1y"] is None and short["close"] == 13.0
    assert "need 60" in short["reason"]
    stale = vc.vix_context(series([13.0] * 100, last=date(2026, 10, 1)), NOW)
    assert stale["state"] == "UNAVAILABLE" and "stale" in stale["reason"]


def test_the_daily_scan_stores_india_vix_with_the_index_series():
    import inspect
    from orchestrator.ideas import service
    src = inspect.getsource(service.IdeasService.scan)
    assert "vix_context.DAILY_KEY" in src and "vix_context.KITE_TOKEN" in src and vc.KITE_TOKEN == 264969

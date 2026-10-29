"""T-400.6 stop distance against volatility: design example 4, review M2 (units never mixed) and should-fix 7."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from market_contracts import stop_check as sc

IST = timezone(timedelta(hours=5, minutes=30))
CFG = {"stop_check": {"atr_multiple": 1.0, "daily_atr_multiple": 1.0,
                      "setup_timeframe_by_family": {"INTRADAY_BREAKOUT": "5m", "ENGINE": "5m"}}}
MIDDAY = datetime(2026, 10, 8, 12, 0, tzinfo=IST)


def a(distance, atr=38.0, daily=230.0, tf="15m", now=MIDDAY, underlying="NIFTY"):
    return sc.check(path="UNDERLYING", distance=distance, atr_setup=atr, timeframe=tf, atr_daily=daily,
                    underlying=underlying, now=now, cfg=CFG)


def test_example_4_too_tight_ok_too_wide():
    tight = a(25)
    assert tight["stop_atr_setup"] == 0.66 and tight["label"] == "TOO_TIGHT" and tight["advisory"] is True
    ok = a(60)
    assert (ok["stop_atr_setup"], ok["stop_atr_daily"], ok["label"]) == (1.58, 0.26, "OK")
    wide = a(260, atr=38.0)
    assert wide["stop_atr_daily"] == 1.13 and wide["label"] == "TOO_WIDE"
    assert "convention (1 x ATR), not fitted" in tight["text"]


def test_example_4_index_spot_frozen_after_15_15_is_unavailable():
    late = a(60, now=datetime(2026, 10, 8, 15, 16, tzinfo=IST))
    assert late["label"] == "UNAVAILABLE" and "frozen" in late["reason"]
    stock = a(60, now=datetime(2026, 10, 8, 15, 16, tzinfo=IST), underlying="RELIANCE")
    assert stock["label"] == "OK"


def test_m2_no_timeframe_means_unavailable_never_defaulted_to_15m():
    assert sc.setup_timeframe({"family": "STAGED_BREAKOUT"}, CFG) is None
    assert sc.setup_timeframe({"family": "INTRADAY_BREAKOUT"}, CFG) == "5m"
    assert sc.setup_timeframe({"family": "X", "setup_timeframe": "1m"}, CFG) == "1m"
    r = a(60, tf=None)
    assert r["label"] == "UNAVAILABLE" and "never defaulted" in r["reason"]


def test_m2_premium_path_has_no_daily_test_and_missing_atr_is_unavailable():
    r = sc.check(path="PREMIUM", distance=24.0, atr_setup=10.0, timeframe="5m", atr_daily=1.0, cfg=CFG)
    assert r["label"] == "OK" and r["stop_atr_daily"] is None and r["unit"] == "premium points"
    r = sc.check(path="PREMIUM", distance=24.0, atr_setup=None, timeframe="5m", cfg=CFG)
    assert r["label"] == "UNAVAILABLE"


def test_stop_near_level_is_one_atr_from_the_invalidation_in_the_same_units():
    """Design example 5: invalidation 24,940, ATR(15m) 38 -> alert level 24,978 (long exposure)."""
    assert sc.near_level(path="UNDERLYING", level=24940.0, side=1, atr_setup=38.0, cfg=CFG) == 24978.0
    assert sc.near_level(path="UNDERLYING", level=24940.0, side=1, atr_setup=None, cfg=CFG) is None

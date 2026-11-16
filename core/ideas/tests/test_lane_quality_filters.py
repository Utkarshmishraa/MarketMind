"""Owner 12 Nov 2026 ("keep tuning and fixing the alert lane so the user is not overwhelmed"): the lane's optional
quality filters (config/ideas.yaml option_lane.quality, default off). Fixed instants, mocked quotes; SIMULATED prices.
Fails on the code before: no quality block was read and a Rs 3 option whose tick is 1.7 % of its premium alerted."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from ideas.ideas.option_lane import check, record
from shared.contracts.ideas_params import load_params

UTC = timezone.utc
NOW = datetime(2026, 11, 6, 5, 0, tzinfo=UTC)   # 10:30 IST
CLOSE = NOW + timedelta(hours=5)
BASE = {"quote_max_age_s": 15, "max_half_spread_pct": 1.5, "min_oi_lots": 100, "min_minutes_left": 15, "order_lots": 1,
        "min_volume_lots": 100}
CONTRACT = {"tradingsymbol": "IDEA26NOV10CE", "lot_size": 1000, "tick_size": 0.05}


def _quote(bid=2.98, ask=3.0, oi=500000, volume=200000):   # T-3558: the lane judges volume (200 lots of 1000)
    return ({"tradingsymbol": CONTRACT["tradingsymbol"], "source": "KITE_WS_LIVE",
             "timestamp": (NOW - timedelta(seconds=2)).isoformat(),
             "leg": {"bidprice": bid, "askPrice": ask, "openInterest": oi, "bidQty": 100000, "askQty": 100000, "totalTradedVolume": volume}}, None)


def cfg(**quality):
    return {**BASE, "quality": check.quality_settings({"enabled": True, **quality}) if quality else None}


def test_on_in_the_shipped_config_by_owner_decision_and_absent_means_off():
    # owner 12 Nov 2026: the quality filter is on (minimum premium Rs 20, one tick at most 0.25 % of the premium)
    assert check.settings(load_params())["quality"] == {"min_premium": 20.0, "max_tick_pct": 0.25}
    assert check.quality_settings(None) is None
    assert check.quality_settings({"enabled": False, "min_premium": 20}) is None


def test_invalid_limits_fail_closed():
    with pytest.raises(check.LaneConfigError):
        check.quality_settings({"min_premium": 20})              # enabled missing
    with pytest.raises(check.LaneConfigError):
        check.quality_settings({"enabled": True, "max_tick_pct": 0})
    with pytest.raises(check.LaneConfigError):
        check.quality_settings({"enabled": True, "min_premium": True})


def test_off_the_four_tests_alone_decide():
    assert check.judge(_quote(), CONTRACT, NOW, CLOSE, cfg()).passed


def test_a_cheap_premium_is_refused_by_quality_with_its_numbers():
    v = check.judge(_quote(), CONTRACT, NOW, CLOSE, cfg(min_premium=20))
    assert not v.passed and v.failed == check.QUALITY and v.final
    assert "premium" in v.words and "min" in v.words and v.facts["quality"]["min_premium"] == 20


def test_a_tick_too_large_for_the_premium_is_refused_and_the_contracts_own_tick_counts():
    v = check.judge(_quote(), CONTRACT, NOW, CLOSE, cfg(max_tick_pct=0.5))   # 0.05 / 3.0 = 1.67 %
    assert v.failed == check.QUALITY and "1.667% of the premium" in v.words
    fine = {**CONTRACT, "tick_size": 0.01}                                    # 0.01 / 3.0 = 0.33 %
    assert check.judge(_quote(), fine, NOW, CLOSE, cfg(max_tick_pct=0.5)).passed


def test_spread_and_oi_tighter_than_the_four_tests():
    wide = check.judge(_quote(bid=2.95, ask=3.0), CONTRACT, NOW, CLOSE, cfg(max_half_spread_pct=0.5))
    assert wide.failed == check.QUALITY and "spread" in wide.words
    thin = check.judge(_quote(oi=150000), CONTRACT, NOW, CLOSE, cfg(min_oi_lots=500))   # 150 lots
    assert thin.failed == check.QUALITY and "OI 150 lots" in thin.words


def test_a_replay_bar_quote_runs_every_quality_filter_on_its_estimates():
    """Review C F-1 (17 Nov 2026): a bar-priced replay quote carries estimated bid, ask and OI; the quality filters
    judge them (before, OI and spread were "not recorded" and passed unjudged)."""
    quote, _why = _quote()
    bar = ({**quote, "source": "RECORDED_BARS", check.REPLAY_BARS: {"spread": "measured"}}, None)
    assert check.judge(bar, CONTRACT, NOW, CLOSE, cfg(min_premium=20)).failed == check.QUALITY
    refused = check.judge(bar, CONTRACT, NOW, CLOSE, cfg(min_oi_lots=600))     # 500 lots estimated
    assert refused.failed == check.QUALITY and refused.facts["judged_on"] == check.BARS_ESTIMATED
    assert check.judge(bar, CONTRACT, NOW, CLOSE, cfg(min_oi_lots=500)).passed


def test_a_quality_refusal_is_log_only_never_a_desk_row():
    assert check.QUALITY in record.LOG_ONLY_CHECKS

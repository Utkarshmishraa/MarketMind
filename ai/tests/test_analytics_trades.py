from datetime import UTC, datetime, timedelta

import pytest

from aiad.analytics.trades import (
    MIN_GROUP_TRADES,
    TradeRecord,
    analyze_trades,
    reliability,
    wilson_interval,
)

T0 = datetime(2026, 9, 30, 4, 0, tzinfo=UTC)  # 09:30 IST


def trade(i, pnl, **kw):
    return {"trade_id": f"t{i}", "state": "CLOSED", "pnl_points": pnl,
            "closed_at": T0 + timedelta(minutes=i), **kw}


def series(pnls, **kw):
    return [trade(i, p, **kw) for i, p in enumerate(pnls)]


def test_headline_numbers_match_a_hand_calculation():
    a = analyze_trades(series([10, -5, 15, -5, -5, 20]))
    s = a.overall
    assert (s.n_closed, s.wins, s.losses, s.flat) == (6, 3, 3, 0)
    assert s.win_rate == 0.5 and s.avg_win_points == 15 and s.avg_loss_points == -5
    assert s.payoff_ratio == 3.0 and s.expectancy_points == 5.0 and s.total_points == 30
    assert s.profit_factor == 3.0  # 45 won / 15 lost
    assert s.max_drawdown_points == 10  # cumulative 10,5,20,15,10,30: peak 20 down to 10
    assert s.longest_losing_streak == 2 and s.median_points == 2.5
    lo, hi = s.win_rate_ci95
    assert lo == pytest.approx(0.188, abs=0.002) and hi == pytest.approx(0.812, abs=0.002)


def test_order_for_drawdown_and_streaks_follows_closing_time_not_input_order():
    shuffled = [trade(3, -5), trade(0, 10), trade(2, 15), trade(1, -5), trade(5, 20), trade(4, -5)]
    assert analyze_trades(shuffled).overall.max_drawdown_points == 10


def test_no_trades_and_all_open_trades_are_handled_without_inventing_numbers():
    empty = analyze_trades([])
    assert empty.overall.n_closed == 0 and empty.overall.win_rate is None and empty.overall.expectancy_points is None
    open_only = analyze_trades([{"trade_id": "a", "state": "OPEN"}, {"trade_id": "b", "state": "TRACKING"}])
    assert open_only.overall.n_closed == 0 and open_only.excluded["not_closed"] == 2
    assert any("not closed" in w for w in open_only.warnings)


def test_pnl_is_derived_from_entry_and_exit_and_missing_outcomes_are_excluded_not_zeroed():
    a = analyze_trades([
        {"trade_id": "a", "state": "CLOSED", "entry_price": 100, "exit_price": 130},
        {"trade_id": "b", "state": "CLOSED", "entry_price": 100, "exit_price": 90},
        {"trade_id": "c", "state": "CLOSED"},  # closed but no outcome data
    ])
    assert a.overall.n_closed == 2 and a.overall.total_points == 20
    assert a.excluded["no_outcome"] == 1 and any("no outcome" in w for w in a.warnings)


def test_no_losses_means_profit_factor_is_none_not_infinity():
    s = analyze_trades(series([5, 7, 9])).overall
    assert s.losses == 0 and s.profit_factor is None and s.avg_loss_points is None and s.payoff_ratio is None


def test_r_multiples_use_the_stop_when_known_and_only_then():
    a = analyze_trades([
        trade(0, 20, entry_price=100, stop=90),   # +2R
        trade(1, -10, entry_price=100, stop=90),  # -1R
        trade(2, 5),                              # no stop: excluded from R, kept in points
    ])
    assert a.overall.r_trades == 2 and a.overall.avg_r == pytest.approx(0.5) and a.overall.n_closed == 3


def test_rupee_value_needs_lot_size_and_is_otherwise_absent():
    with_lots = analyze_trades([trade(0, 10, lot_size=75), trade(1, -4, lot_size=75)]).overall
    assert with_lots.total_value == 10 * 75 - 4 * 75
    assert analyze_trades(series([10, -4])).overall.total_value is None


@pytest.mark.parametrize(("n", "label"), [(0, "insufficient"), (9, "insufficient"), (10, "low"),
                                           (29, "low"), (30, "moderate"), (99, "moderate"), (100, "reasonable")])
def test_reliability_labels(n, label):
    assert reliability(n).label == label


def test_small_overall_sample_warns_and_large_one_does_not():
    assert any("too few" in w for w in analyze_trades(series([1, -1, 2])).warnings)
    big = analyze_trades(series([3, -2] * 60))
    assert big.overall.reliability.label == "reasonable" and not any("too few" in w for w in big.warnings)


def test_breakdowns_flag_thin_groups_instead_of_presenting_them_as_findings():
    rows = series([5] * 6, regime="TRENDING_BULLISH") + [trade(10, -3, regime="RANGE_BOUND")]
    a = analyze_trades(rows)
    groups = {g.key: g for g in a.breakdowns["regime"]}
    assert not groups["TRENDING_BULLISH"].insufficient_sample and groups["TRENDING_BULLISH"].stats.n_closed == 6
    assert groups["RANGE_BOUND"].insufficient_sample and 1 < MIN_GROUP_TRADES
    assert any("not findings" in w for w in a.warnings)


def test_hour_breakdown_uses_ist_and_never_guesses_a_timezone_for_naive_timestamps():
    aware = analyze_trades([trade(0, 5, opened_at=T0)])
    assert [g.key for g in aware.breakdowns["hour_ist"]] == ["09:00 IST"]  # 04:00 UTC = 09:30 IST
    naive = analyze_trades([trade(0, 5, opened_at=datetime(2026, 9, 30, 9, 30))])  # noqa: DTZ001 - naive on purpose
    assert "hour_ist" not in naive.breakdowns and naive.excluded["no_hour_ist"] == 1


def test_facts_are_a_flat_citable_summary_with_sample_size():
    f = analyze_trades(series([10, -5, 15, -5, -5, 20])).facts
    assert f["trades_closed"] == 6 and f["win_rate_pct"] == 50.0 and f["profit_factor"] == 3.0
    assert f["reliability"] == "insufficient" and f["win_rate_ci95_low_pct"] == pytest.approx(18.8, abs=0.2)


def test_wilson_interval_edges():
    assert wilson_interval(0, 0) is None
    lo, hi = wilson_interval(0, 10)
    assert lo == 0.0 and 0.0 < hi < 0.35
    lo, hi = wilson_interval(10, 10)
    assert hi == pytest.approx(1.0) and 0.65 < lo < 1.0


def test_bad_input_is_rejected_loudly():
    with pytest.raises(ValueError):
        TradeRecord.model_validate({"trade_id": "x", "direction": "SIDEWAYS"})
    with pytest.raises(ValueError):
        TradeRecord.model_validate({"trade_id": "x", "lot_size": 0})
    # unknown extra fields from a richer export are ignored, not fatal
    assert TradeRecord.model_validate({"trade_id": "x", "payload_json": "{}", "notes": "n"}).trade_id == "x"

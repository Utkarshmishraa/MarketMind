"""T-3284 (owner 9 Nov 2026: "we needed to refactor the code, not change them totally"): the Trades rebuild dropped the
equity and drawdown chart and the Performance figures (expectancy, profit factor, max drawdown, charges, longest losing
streak). They are back as the Trades view's results part `performance` (one prepared view, owner-private like the rest
of it). Fails on the old code: view_results had no `performance` and analytics no equity_curve / streaks. Fixed dates,
SIMULATED legs, no Kite."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from trades import analytics, view_results
from trades.personal_trades import PersonalConfig, PersonalTracker
from trades.storage import TradeRepository

UTC = timezone.utc
TODAY = date(2026, 11, 6)


def _leg(leg_id: str, net: float, day: int, r: float | None = None) -> dict:
    exit_at = datetime(2026, 11, day, 5, 35, tzinfo=UTC)
    return {"id": leg_id, "tradingsymbol": "NIFTY26NOV24500CE", "entry_at": (exit_at - timedelta(hours=1)).isoformat(),
            "exit_at": exit_at.isoformat(), "net_pnl": net, "gross_pnl": net + 40.0, "costs": {"total": 40.0},
            "side": "BUY", "kind": "OPTION", "r_multiple": r}


def test_equity_curve_draws_the_drawdown_below_the_running_peak():
    rows = analytics.normalise([_leg("a", 1000.0, 2), _leg("b", -1500.0, 3), _leg("c", 700.0, 4), _leg("d", 900.0, 5)])
    points, mdd = analytics.equity_curve(rows)
    assert [p["equity"] for p in points] == [1000.0, -500.0, 200.0, 1100.0]
    assert [p["drawdown"] for p in points] == [0.0, -1500.0, -800.0, 0.0]
    assert mdd["value"] == -1500.0 and mdd["recovered"] is True and mdd["n"] == 4
    assert analytics.streaks(rows)["longest_win"] == 2 and analytics.streaks(rows)["longest_loss"] == 1


def test_one_trade_is_too_few_for_a_curve_never_a_flat_line():
    points, mdd = analytics.equity_curve(analytics.normalise([_leg("a", 1000.0, 2)]))
    assert points == [] and mdd["reason"] == "LOW_SAMPLE" and mdd["min_n"] == 2


def test_the_trades_view_results_part_carries_the_performance_figures_and_the_equity_points(tmp_path):
    repo = TradeRepository(tmp_path / "t.sqlite3")
    repo.initialize()
    tracker = PersonalTracker(repo, PersonalConfig())
    tracker.initialize()
    legs = [_leg("a", 1000.0, 2, 1.0), _leg("b", -1500.0, 3, -1.2), _leg("c", 700.0, 4)]
    body = view_results.results(tracker, legs, TODAY - timedelta(days=30), TODAY, {"losing_types_lookback_days": 60.0})
    perf = body["performance"]
    assert set(perf["figures"]) == {"net_pnl", "win_rate", "expectancy", "expectancy_r", "profit_factor", "charges"}
    assert perf["figures"]["net_pnl"]["value"] == 200.0 and perf["figures"]["charges"]["value"] == 120.0
    assert perf["figures"]["expectancy"]["reason"] == "LOW_SAMPLE", "below 20 trades the figure says so, never a guess"
    assert [p["equity"] for p in perf["equity"]] == [1000.0, -500.0, 200.0]
    assert perf["max_drawdown"]["value"] == -1500.0
    assert perf["streaks"]["longest_loss"] == 1 and perf["r_unknown"] == 1
    assert [(d["date"], d["net"], d["cumulative"]) for d in perf["days"]] == [
        ("2026-11-02", 1000.0, 1000.0), ("2026-11-03", -1500.0, -500.0), ("2026-11-04", 700.0, 200.0)]


def test_an_early_figure_is_sent_beside_its_low_sample_flag():
    """Owner 12 Nov 2026: below 20 trades the page shows the figure with an "early" mark, so the service sends it as
    `provisional_value` and keeps the LOW_SAMPLE flag (and `value` null). Fails on the old code: no provisional value."""
    o = analytics.overview(analytics.normalise([_leg("a", 1000.0, 2, 1.0), _leg("b", -1500.0, 3, -1.2), _leg("c", 700.0, 4)]))
    for key, early in (("expectancy", 66.67), ("profit_factor", 1.13), ("expectancy_r", -0.1)):
        assert o[key]["reason"] == "LOW_SAMPLE" and o[key]["value"] is None and o[key]["min_n"] == 20, key
        assert o[key]["provisional_value"] == early, key
    no_loss = analytics.overview(analytics.normalise([_leg("a", 1000.0, 2)]))
    assert no_loss["profit_factor"]["provisional_value"] is None, "no loss yet: no profit factor, early or not"
    assert no_loss["expectancy_r"]["provisional_value"] is None, "no recorded stop: no trade R"

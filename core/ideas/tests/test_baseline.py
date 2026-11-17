"""T-293 reporting baseline: helper maths, the refusal rule and the additive wiring."""
from __future__ import annotations

import random

from backtest import baseline as b


def test_break_even_and_no_skill_closed_form():
    assert b.break_even_rate(1.0) == 0.5
    assert b.break_even_rate(2.0) == round(1 / 3, 4)
    assert b.no_skill_baseline(1.5) == 0.4
    assert b.break_even_rate(0) is None and b.break_even_rate(None) is None


def test_break_even_after_costs_is_higher_and_capped():
    assert b.break_even_rate_after_costs(1.0, 0.1) == 0.55
    assert b.break_even_rate_after_costs(1.0, 0.0) == b.break_even_rate(1.0)
    assert b.break_even_rate_after_costs(0.1, 5.0) == 1.0
    assert b.break_even_rate_after_costs(1.0, None) is None


def test_cost_model_variant_uses_costs_yaml():
    cost = b.cost_rupees_from_model(100.0, 100.0, 50, 1, symbol="ABC26NOV100CE")
    assert cost > 0
    c = b.cost_in_r(cost, 20.0 * 50)
    assert 0 < c < 1
    assert b.break_even_rate_after_costs(2.0, c) > b.break_even_rate(2.0)


def test_wilson_interval_brackets_the_rate():
    lo, hi = b.wilson_interval(20, 40)
    assert lo < 0.5 < hi
    assert b.wilson_interval(0, 0) is None


def test_shuffle_baseline_matches_closed_form_on_a_driftless_walk():
    rng = random.Random(1)
    price, bars = 100.0, []
    for _ in range(6000):
        step = rng.choice((-1.0, 1.0))
        new = price + step
        bars.append((new, max(price, new), min(price, new)))
        price = new
    res = b.shuffle_baseline(bars, risk_points=5.0, reward_points=5.0, max_starts=3000, seed=7)
    assert res["starts"] == 3000
    assert abs(res["p"] - 0.5) < 0.05
    res2 = b.shuffle_baseline(bars, risk_points=5.0, reward_points=10.0, max_starts=3000, seed=7)
    assert abs(res2["p"] - 1 / 3) < 0.05
    assert b.shuffle_baseline(bars, 5.0, 5.0, max_starts=100, seed=3) == b.shuffle_baseline(bars, 5.0, 5.0, max_starts=100, seed=3)


def test_shuffle_baseline_stop_first_on_both_touch_and_bad_input():
    bars = [(100.0, 100.0, 100.0), (100.0, 110.0, 90.0), (100.0, 100.0, 100.0)]
    assert b.shuffle_baseline(bars, 5.0, 5.0)["hits"] == 0
    assert b.shuffle_baseline(bars, 0.0, 5.0)["p"] is None


def test_expectancy_interval_is_seeded_and_session_clustered():
    vals = [10.0, -5.0, 8.0, -4.0, 6.0, 7.0, -3.0, 9.0]
    sessions = ["a", "a", "b", "b", "c", "c", "d", "d"]
    one = b.expectancy_interval(vals, sessions, samples=500, seed=1)
    assert one == b.expectancy_interval(vals, sessions, samples=500, seed=1)
    assert one["resampled"] == "session" and one["ci"][0] <= one["mean"] <= one["ci"][1]
    assert b.expectancy_interval(vals, None, samples=200)["resampled"] == "trade"
    assert b.expectancy_interval([], None)["mean"] is None


def test_excursion_summary_splits_winners_and_losers():
    rows = [{"outcome": "T1_BEFORE_STOP", "mfe_r": 1.5, "mae_r": 0.2}, {"outcome": "T1_BEFORE_STOP", "mfe_r": 2.0, "mae_r": 0.4},
            {"outcome": "STOP_FIRST", "mfe_r": 0.3, "mae_r": 1.0}]
    out = b.excursion_summary(iter(rows))
    assert out["winners"] == {"n": 2, "median_mfe_r": 1.75, "median_mae_r": 0.3}
    assert out["losers"]["n"] == 1


def test_formatter_refuses_small_n_and_missing_baseline():
    assert "n too small" in b.format_rate(5, 10, 0.5, min_n=30)
    assert "%" not in b.format_rate(5, 10, 0.5, min_n=30).split("(")[0]
    assert "not shown without a no-skill baseline" in b.format_rate(20, 40, None, min_n=30)
    assert b.format_rate(None, 0, 0.5, min_n=30).endswith("(n=0)")
    ok = b.format_rate(24, 40, 0.5, [0.45, 0.74], 0.55, min_n=30)
    assert "n=40" in ok and "no-skill 50.0%" in ok and "break-even after costs 55.0%" in ok and "60.0%" in ok


def test_min_n_is_configurable():
    assert "n too small" in b.format_rate(12, 20, 0.5, min_n=30)
    assert "n=20" in b.format_rate(12, 20, 0.5, min_n=10)
    assert b.rate_block(12, 20, rr=1.0, validation={"reporting": {"min_n": 10}})["sufficient"] is True
    assert b.rate_block(12, 20, rr=1.0)["sufficient"] is False


def _trade(i, win):
    return {"outcome": "T1_BEFORE_STOP" if win else "STOP_FIRST", "net_rupees": 600.0 if win else -420.0,
            "risk_rupees": 400.0, "reward_rupees": 800.0, "cost_rupees": 40.0, "session": f"2026-09-{1 + i % 10:02d}",
            "mfe_r": 2.0 if win else 0.3, "mae_r": 0.3 if win else 1.0}


def test_block_from_trades_small_and_large():
    small = b.block_from_trades([_trade(i, i % 2 == 0) for i in range(10)])
    assert small["sufficient"] is False and "n too small" in small["text"]
    assert small["expectancy_rupees"]["note"].startswith("n too small")
    rows = [_trade(i, i % 3 == 0) for i in range(60)]
    big = b.block_from_trades(rows)
    assert big["sufficient"] and big["no_skill_rate"] == round(1 / 3, 4)
    assert big["break_even_after_costs"] == round((1 + 0.1) / 3, 4)
    assert "n=60" in big["text"] and big["expectancy_rupees"]["ci"]
    assert "expectancy_rupees" not in b.block_from_trades(rows, expectancy=False)
    unlabelled = [{"outcome": "NO_DATA", "net_rupees": None}]
    assert b.block_from_trades(unlabelled)["n"] == 0


def test_backtest_summarise_gets_an_additive_baseline_block():
    from backtest.core import stats
    rows = [{**_trade(i, i % 2 == 0), "entry_at": f"2026-09-{1 + i % 10:02d}T10:{i % 60:02d}", "symbol": "X",
             "contract": "C"} for i in range(40)]
    out = stats.summarise(rows)
    assert out["t1_rate"] == 0.5 and out["n"] == 40          # existing fields untouched
    assert out["baseline"]["n"] == 40 and out["baseline"]["no_skill_rate"] == round(1 / 3, 4)


def test_picks_backtest_block_always_carries_a_baseline(tmp_path):
    """A legacy summary (no baseline) gets its block from the lookup view's writer (T-3004: picks import no backtest)."""
    import json
    from backtest.core import lookup
    from ideas.ideas import picks_scoring
    from shared.contracts import backtest_lookup
    path = tmp_path / "stats.json"
    path.write_text(json.dumps({"generated_at": "2026-11-01T00:00:00+00:00", "universe": {}, "symbols": {"X": {
        "f|CE": {"REAL_OPTION|minute": {"development": {"n": 12, "t1_rate": 0.5, "from": "a", "to": "b"}}}}}}))
    found = backtest_lookup.answer(lookup.record({"lookup": {}}, path), "X", "f", "CE")
    out = picks_scoring.backtest_evidence("X", "f", "BUY", True, "advisory", lookup=lambda *a, **k: found)
    assert out["hit_rate"] == 0.5 and out["n"] == 12            # existing fields untouched
    assert "n too small" in out["baseline"]["text"]


def test_daily_contexts_survive_a_zero_close_bar_in_the_history():
    # 6 Oct 2026: backtest_run crashed with ZeroDivisionError on a bar whose close was 0 twenty sessions earlier.
    from ideas.ideas.equity import daily_contexts
    from shared.contracts.bar import Bar
    from datetime import datetime
    bars = [Bar(datetime(2026, 1, 1 + i % 28, 9, 15), 100, 101, 99, 0.0 if i == 0 else 100.0, 1000) for i in range(30)]
    contexts = daily_contexts("TEST", bars)
    assert len(contexts) == 30 and contexts[20].ret20 is None and contexts[21].ret20 == 0.0

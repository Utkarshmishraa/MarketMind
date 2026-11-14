"""T-3365: the split measurement of the modelled-premium haircut. Each trade counts in its backtest row (FAMILY|SIDE) and
in each driver group; a group under the minimum sample is THIN, never MEASURED. SIMULATED items; no Kite, no orders."""
from __future__ import annotations

from backtest import model_bound
from backtest.tools import haircut_split as H


def _item(session, gap, family="F", side="CE"):
    return {"session": session, "family": family, "side": side, "kind": "STOCK", "money": "ATM", "dte": "7-13",
            "premium": "10-50", "trend": "TREND_UP", "gap": gap, "recorded": -gap, "model": 0.0,
            "premium_value": 1000.0}


def test_a_trade_counts_in_its_row_and_each_driver():
    keys = H.keys_of(_item("2026-10-01", 1.0))
    assert {"ALL", "row=F|CE", "kind=STOCK", "m=ATM", "dte=7-13", "premium=10-50", "trend=TREND_UP",
            "kind=STOCK|m=ATM"} <= set(keys)


def test_a_staged_row_relabels_with_both_entry_orders():
    # old code: iv_benchmark read engine.STOP, which the engine no longer exports (AttributeError on any staged row)
    from backtest.tools import iv_benchmark
    assert iv_benchmark._orders({"family": "STAGED_BREAKOUT"}) == ("STOP", "MARKET")
    assert iv_benchmark._orders({"family": "INTRADAY_44EMA_PULLBACK"}) == ("MARKET",)


def test_premium_bands():
    assert [H.premium_band(p) for p in (0.5, 10.0, 199.9, 200.0)] == ["<10", "10-50", "50-200", "200+"]


def test_a_small_group_is_thin_and_a_large_one_measured():
    thin = H.group_stats([_item(f"2026-10-{d:02d}", 100.0) for d in range(1, 21)])
    assert thin["basis"] == "THIN" and thin["mean_gap_rs"] == 100.0 and thin["gap_pct_of_premium"] == 10.0
    many = [_item(f"2026-10-{d:02d}", 50.0 + d) for d in range(1, 21) for _ in range(6)]
    got = H.group_stats(many)
    assert got["basis"] == "MEASURED" and got["n"] == 120 and got["sessions"] == 20
    assert got["ci95_rs"][0] < got["mean_gap_rs"] < got["ci95_rs"][1]


# ── the proof rule's per-row haircut (backtest.model_bound.row_haircut -> ideas type_lifecycle._haircut) ──

BENCH = {"measured_on": "2026-11-14", "model_gain_rs_per_trade": 180.0,
         "by_row": {"BIG|CE": {"model_gain_rs_per_trade": 300.0, "trades": 150, "sessions": 20, "basis": "MEASURED"},
                    "SMALL|CE": {"model_gain_rs_per_trade": 40.0, "trades": 150, "sessions": 20, "basis": "MEASURED"},
                    "THINROW|PE": {"model_gain_rs_per_trade": 900.0, "trades": 8, "sessions": 3, "basis": "THIN"}}}


def test_a_measured_row_above_the_pool_is_cut_by_its_own_figure():
    assert model_bound.row_haircut(BENCH, "BIG", "CE") == {"rs_per_trade": 300.0, "basis": "MEASURED",
                                                          "key": "BIG|CE", "trades": 150}


def test_a_lower_thin_or_missing_row_keeps_the_pooled_figure():
    # old code: one pooled figure for every row; a lower in-sample split never loosens the proof rule
    assert model_bound.row_haircut(BENCH, "SMALL", "CE")["rs_per_trade"] == 180.0
    thin = model_bound.row_haircut(BENCH, "THINROW", "PE")
    assert thin["rs_per_trade"] == 180.0 and thin["basis"] == "POOLED_UNCALIBRATED"
    assert model_bound.row_haircut(BENCH, "NEW", "CE")["basis"] == "POOLED_UNCALIBRATED"
    assert model_bound.row_haircut(None, "BIG", "CE") is None


def test_the_committed_block_reads_with_its_rows():
    bench = model_bound.benchmark()
    assert bench["model_gain_rs_per_trade"] > 0 and isinstance(bench["by_row"], dict)
    for cell in bench["by_row"].values():
        assert cell["basis"] in ("MEASURED", "THIN")


def test_the_proof_rule_cuts_each_row_by_its_own_figure():
    from ideas.ideas.type_lifecycle import _haircut
    bound = {"state": "UPPER_BOUND", "text": "x", "benchmark": BENCH}
    rows = [{"family": "BIG", "side": "CE", "trades": 100, "expectancy_rs": 400.0, "upper_bound": bound},
            {"family": "SMALL", "side": "CE", "trades": 100, "expectancy_rs": 400.0, "upper_bound": bound}]
    got = _haircut(rows, 200)
    # 100 x 300 + 100 x 180 off 80,000: (80,000 - 48,000) / 200 = 160; old code took 180 off both: 220
    assert got["expectancy_after_haircut_rs"] == 160.0 and got["haircut_rs_per_trade"] == 240.0
    assert [b["basis"] for b in got["haircut_basis"]] == ["MEASURED", "POOLED"]

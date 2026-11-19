"""T-4129: backtest reports at fixed-fraction risk per trade, Kelly as information only (a quarter at most, 0 without a
proven edge from the deflated Sharpe test), martingale or doubling sizing refused."""
from __future__ import annotations

import pytest

from backtest.core import certify, engine, load_config, sizing

CONFIG = {"sizing": {"equity_rupees": 1_000_000, "risk_fractions": [0.0025, 0.005], "kelly_cap": 0.25}}


def _trade(session, r, family="ORB60", layer="EQUITY"):
    return {"family": family, "layer": layer, "session": session, "entry_at": f"{session}T09:30:00+05:30",
            "symbol": "X", "risk_rupees": 1000.0, "net_rupees": 1000.0 * r}


TRADES = [_trade("2025-01-03", 2.0), _trade("2025-01-01", 1.0), _trade("2025-01-02", -1.0)]   # out of order


def test_fixed_fraction_compounds_each_trades_r_in_trade_order():
    got = sizing.fixed_fraction([1.0, -1.0, 2.0], 1_000_000, 0.005)
    assert got["end_equity_rupees"] == pytest.approx(1_009_974.75)
    assert got["max_drawdown_pct"] == pytest.approx(0.5)
    assert got["return_pct"] == pytest.approx(1.0, abs=0.01)


def test_every_family_is_reported_at_both_fractions_on_the_registry_equity():
    block = sizing.family_sizing(TRADES + [{**_trade("2025-01-01", 1.0), "risk_rupees": 0}], CONFIG)
    (row,) = block["families"]
    assert [p["risk_fraction"] for p in row["fixed_fraction"]] == [0.0025, 0.005]
    assert row["fixed_fraction"][1]["end_equity_rupees"] == pytest.approx(1_009_974.75)   # sorted: +1, -1, +2
    assert row["skipped_no_risk"] == 1 and row["trades_sized"] == 3
    assert block["equity_basis"].startswith("owner preference")


def test_kelly_is_zero_without_a_proven_edge_and_a_quarter_with_one():
    (row,) = sizing.family_sizing(TRADES, CONFIG, [{"family": "ORB60", "layer": "EQUITY",
                                                    "grade": certify.DSR_NO_EDGE}])["families"]
    assert row["kelly"]["fraction"] == 0.0 and "no proven edge" in row["kelly"]["reason"]
    (row,) = sizing.family_sizing(TRADES, CONFIG, [{"family": "ORB60", "layer": "EQUITY",
                                                    "grade": certify.DSR_PASS}])["families"]
    # p = 2/3, b = 1.5 / 1 -> f* = 2/3 - (1/3) / 1.5 = 0.4444; shown a quarter of it
    assert row["kelly"]["fraction"] == pytest.approx(0.1111, abs=1e-4) and row["kelly"]["information_only"]


def test_a_kelly_cap_above_a_quarter_is_refused():
    with pytest.raises(ValueError, match="at most a quarter"):
        sizing.family_sizing(TRADES, {"sizing": {**CONFIG["sizing"], "kelly_cap": 0.5}})


@pytest.mark.parametrize("bad", [{"sizing": {**CONFIG["sizing"], "method": "martingale"}},
                                 {"engine": {"equity": {"position_sizing": "double_after_loss"}}},
                                 {"sizing": {**CONFIG["sizing"], "size_multiplier_after_loss": 2}},
                                 {"paper": {"martingale": True}}])
def test_martingale_or_doubling_is_refused_with_a_clear_error(bad):
    with pytest.raises(sizing.SizingRefused, match="martingale or doubling sizing is refused"):
        sizing.refuse_martingale(bad)
    with pytest.raises(sizing.SizingRefused):
        engine.run(config=bad)          # a backtest run never starts on it


def test_the_committed_config_is_fixed_fraction_and_passes():
    config = load_config()
    sizing.refuse_martingale(config)
    assert config["sizing"] == CONFIG["sizing"]


def test_the_gate_report_text_shows_the_sizing_block():
    report = {"config_version": "v", "sizing": sizing.family_sizing(TRADES, CONFIG)}
    text = certify.format_report(report)
    assert "sizing (report only" in text and "0.25%: return" in text and "Kelly shown 0.0" in text

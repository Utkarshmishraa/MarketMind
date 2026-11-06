"""T-3009 (owner decision 6 Nov 2026 05:30 IST): in the idea-type proof rule (card_readiness.type_proof) a backtest on
MODELLED option prices counts only after a haircut of the measured modelled-price bias per trade (the 6 Nov option
pricing benchmark: the model gave Rs 180 a trade more than the recorded Kite premiums; ONE config value, backtest.yaml
modelled_premium_benchmark.model_gain_rs_per_trade, carried by every MODELLED row's upper_bound). Recorded-price
(REAL_OPTION / EQUITY) rows are unchanged; a modelled row whose benchmark cannot be read proves nothing (fails closed).
Old code: a modelled +Rs 100 a trade backtest supported the type as if the prices were recorded.

SIMULATED records and backtest rows; no Kite, no network, no orders."""
from __future__ import annotations

from backtest import model_bound
from ideas.ideas import card_readiness
from ideas.ideas import type_lifecycle as L
from ideas.tests.proof_fixtures import with_days
from ideas.tests.test_t2688_idea_type_proof import cfg  # noqa: F401  (fixture)

KEY = ("STAGED_BREAKOUT", "BUY", "OPTION")
BENCH = {"measured_on": "2026-11-06", "trades": 1191, "model_gain_rs_per_trade": 180.0, "ci95_rs_per_trade": [94.0, 261.0]}
GOOD = {KEY: with_days({"n": 40, "mean_net_rupees": 300.0, "mean_net_r": 0.2})}
MODELLED = "MODELLED|5minute"


def _row(expectancy, trades=1000, modelled=None, bench=BENCH, layer=MODELLED):
    row = {"family": "STAGED_BREAKOUT", "side": "CE", "trades": trades, "expectancy_rs": expectancy,
           "certification": "NOT_CERTIFIED", "upper_bound": model_bound.upper_bound(layer, bench) if bench else None}
    if bench is None and layer == MODELLED:   # a modelled row whose benchmark could not be read
        row["upper_bound"] = {"state": "UPPER_BOUND", "text": "x", "benchmark": None}
    if modelled is not None:
        row["modelled_trades"] = modelled
    return row


def test_the_haircut_is_the_one_config_value():
    assert model_bound.benchmark()["model_gain_rs_per_trade"] == 180.0


def test_a_modelled_backtest_that_stays_positive_after_the_haircut_supports_it(cfg):  # noqa: F811
    proof = card_readiness.type_proof(KEY, GOOD, [_row(250.0)], cfg)
    assert proof["proven"]
    assert ("backtest (modelled prices, ₹180/trade haircut) supports it: +₹70 per trade after the haircut over 1,000 "
            "modelled trades") in proof["line"]
    assert proof["backtest"]["expectancy_after_haircut_rs"] == 70.0 and proof["backtest"]["modelled_trades"] == 1000


def test_a_modelled_backtest_that_turns_negative_after_the_haircut_does_not_support_it(cfg):  # noqa: F811
    proof = card_readiness.type_proof(KEY, GOOD, [_row(100.0)], cfg)    # old code: proven on +₹100
    assert not proof["proven"]
    assert proof["failing"] == ("the backtest (modelled prices, ₹180/trade haircut) does not support it after the "
                                "haircut (1,000 modelled trades, +₹100 per trade after costs, −₹80 after the haircut)")


def test_only_the_modelled_trades_of_a_mixed_row_are_cut(cfg):  # noqa: F811
    ev = L.backtest_evidence(KEY, [_row(100.0, trades=1000, modelled=250)])
    assert ev["haircut_rs_per_trade"] == 180.0 and ev["expectancy_after_haircut_rs"] == 55.0   # 100 - 180 x 250/1000
    assert card_readiness.type_proof(KEY, GOOD, [_row(100.0, trades=1000, modelled=250)], cfg)["proven"]


def test_a_recorded_price_backtest_is_unchanged(cfg):  # noqa: F811
    real = _row(100.0, layer="REAL_OPTION|minute", modelled=0)
    assert real["upper_bound"] is None
    proof = card_readiness.type_proof(KEY, GOOD, [real], cfg)
    assert proof["proven"] and "backtest +₹100 per trade over 1,000 modelled trades" in proof["line"]
    assert "haircut" not in proof["line"]


def test_an_unreadable_haircut_fails_closed(cfg):  # noqa: F811
    proof = card_readiness.type_proof(KEY, GOOD, [_row(500.0, bench=None)], cfg)
    assert not proof["proven"]
    assert "the modelled-price haircut could not be read" in proof["failing"]

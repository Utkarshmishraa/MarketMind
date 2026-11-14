"""T-2997 (6 Nov 2026 option pricing benchmark, T-2647): MODELLED option premiums are too kind to the trades (+Rs 180 a
trade against the recorded premiums on 1,191 REAL_OPTION trades, 95 % interval +94 .. +261; the STAGED families' sign
turns within +-20 % IV; all stock trades flip from -Rs 2,00,511 recorded to +Rs 6,769 modelled). Every reader that
shows a MODELLED-layer figure labels it an UPPER BOUND in plain words, from ONE config value (backtest.yaml
modelled_premium_benchmark, read by backtest/model_bound.py): the Backtest page family rows (backtest_summary), the
certification list (certification_distance), the Desk's past-results figures (backtest_gate hold_figures) and the idea
type stage / proof line (type_lifecycle, card_readiness). A label never turns a MODELLED figure into a pass: the
modelled cell still holds and is never certified (T-497). Old code: no label anywhere (no model_bound module).

SIMULATED cells, rows and verdicts; no Kite, no network, no orders.
"""
from __future__ import annotations

from backtest.core import live_verdict
import copy

from backtest import model_bound
from backtest.core import gate_rules, load_config
from ideas import backtest_summary, certification_distance
from ideas.ideas import backtest_gate, card_readiness
from ideas.ideas import type_lifecycle as L
from ideas.tests.proof_fixtures import with_days
from ideas.tests.test_t2688_idea_type_proof import cfg  # noqa: F401  (fixture)
from ideas.tests.test_t497_modelled_screen import COMMITTED, COMMITTED_LAYER, modelled_bundle
from ideas.tests.test_backtest_gate import EVENT, RISK, bundle, good_cell, regime, subject

REAL = "REAL_OPTION|minute"
BENCH = {"measured_on": "2026-11-06", "trades": 1191, "model_gain_rs_per_trade": 180.0, "ci95_rs_per_trade": [94.0, 261.0]}
WORDS = "Modelled option prices: an upper bound (recorded prices lost ₹180 more per trade, likely ₹94 to ₹261)"


def _cell(layer, n, expectancy, family="STAGED_BREAKOUT", side="CE"):
    return {"scope": "UNIVERSE", "family": family, "side": side, "layer": layer, "n": n, "expectancy": expectancy,
            "t1_rate": 0.4, "regime_key": "TREND_UP|VOL2|ALIGNED", "sessions": 50,
            "from_session": "2020-01-01", "to_session": "2026-10-01"}


def _horizon(family, side):
    return {"state": "OK", "sessions": 5}


def test_the_figure_is_one_config_value_and_the_words_are_plain():
    """The committed backtest.yaml block is the benchmark (and the settings registry's documented default)."""
    assert {k: v for k, v in model_bound.benchmark().items() if k != "by_row"} == BENCH   # T-3365 rows: own test
    assert model_bound.text_of(BENCH) == WORDS
    other = model_bound.benchmark({"modelled_premium_benchmark": {"model_gain_rs_per_trade": 250,
                                                                  "ci95_rs_per_trade": [100, 400]}})
    assert "lost ₹250 more per trade, likely ₹100 to ₹400" in model_bound.text_of(other)
    # a missing benchmark keeps the label (never silently dropped), with the figure stated as unknown
    missing = model_bound.upper_bound(COMMITTED_LAYER, config={})
    assert missing["state"] == "UPPER_BOUND" and missing["text"].startswith("Modelled option prices: an upper bound")
    assert "could not be read" in missing["text"] and missing["benchmark"] is None
    raw = load_config()["modelled_premium_benchmark"]
    import yaml
    from pathlib import Path
    registry = yaml.safe_load((Path(backtest_summary.__file__).resolve().parents[1] / "config"
                               / "settings_registry.yaml").read_text(encoding="utf-8"))
    row = [s for s in registry["settings"] if s["id"] == "backtest.modelled_premium_benchmark"][0]
    assert row["default"] == {**raw, "measured_on": str(raw["measured_on"])}


def test_only_a_modelled_layer_is_an_upper_bound():
    assert model_bound.upper_bound(COMMITTED_LAYER, BENCH) == {"state": "UPPER_BOUND", "text": WORDS, "benchmark": BENCH}
    assert model_bound.upper_bound(REAL, BENCH) is None
    assert model_bound.upper_bound(RISK["backtest_gate"]["layers"]["EQUITY"], BENCH) is None
    assert model_bound.upper_bound(None, BENCH) is None
    assert model_bound.upper_bound([REAL, COMMITTED_LAYER], BENCH)["text"] == WORDS


def test_backtest_page_rows_label_the_modelled_figure_and_never_certify_it():
    cells = [_cell(COMMITTED_LAYER, 500, 40.0), _cell(REAL, 100, -150.0),
             _cell(REAL, 80, 20.0, family="INTRADAY_BREAKOUT")]
    rows = {r["family"]: r for r in backtest_summary.summarize(cells, [], horizon=_horizon, bench=BENCH)}
    staged = rows["STAGED_BREAKOUT"]
    assert staged["upper_bound"]["text"] == WORDS and staged["modelled_trades"] == 500 and staged["trades"] == 600
    assert staged["certification"] == "NOT_CERTIFIED" and staged["approval"] is None
    assert rows["INTRADAY_BREAKOUT"]["upper_bound"] is None and rows["INTRADAY_BREAKOUT"]["modelled_trades"] == 0


def test_recent_only_rows_of_a_modelled_layer_are_labelled():
    recent = {"state": "OK", "windows": {"60": {"sessions": 60, "from_session": "2026-08-01", "to_session": "2026-11-04"}},
              "minimum": {"min_trades": 200, "min_sessions": 40},
              "families": {"INTRADAY_BREAKOUT|CE": {"deciding": {"trades": 215, "expectancy_rs": 115.0, "t1_rate": 0.5,
                                                                 "sessions": 15, "enough": False,
                                                                 "layer": COMMITTED_LAYER}}}}
    row = backtest_summary.recent_only_rows([], recent, horizon=_horizon)[0]
    assert row["upper_bound"]["text"] == WORDS and row["certification"] == "NOT_CERTIFIED"


def test_certification_list_says_modelled_cells_are_an_upper_bound():
    report = {"config_version": "v1", "certification": {"cells": [
        {"family": "STAGED_BREAKOUT", "side": "CE", "layer": COMMITTED_LAYER, "status": "MODELLED_SCREEN_ONLY"},
        {"family": "STAGED_BREAKOUT", "side": "CE", "layer": REAL, "status": "PENDING_HOLDOUT_SAMPLE",
         "holdout_trades": 3}]}}
    bound = lambda layer: model_bound.upper_bound(layer, BENCH)  # noqa: E731
    got = certification_distance.closest(report, RISK["backtest_gate"], {"minimum_sample": {"holdout_trades": 30}},
                                         "v1", gate_rules, bound)
    assert got["modelled_upper_bound"] == WORDS
    assert [r["upper_bound"] for r in got["cells"]] == [None]          # the real-option cell is not bounded
    assert got["left_out"] == {"MODELLED_SCREEN_ONLY": 1}              # never listed as a candidate to pass
    assert "an upper bound" in certification_distance.LEFT_OUT["MODELLED_SCREEN_ONLY"]


def test_the_desk_figures_of_a_modelled_verdict_carry_the_label_and_still_hold():
    result = live_verdict.evaluate(subject(), EVENT, regime(), modelled_bundle(), COMMITTED)
    assert result["verdict"] == "HOLD" and result["code"] == "MODELLED_SCREEN_ONLY"   # a label is never a pass
    assert result["upper_bound"]["state"] == "UPPER_BOUND"
    assert result["upper_bound"]["text"] == model_bound.text_of(model_bound.benchmark())
    assert live_verdict.hold_figures(result)["upper_bound"] == result["upper_bound"]
    config = copy.deepcopy(COMMITTED)
    config["gate"]["layers"]["OPTION"] = REAL
    real = live_verdict.evaluate(subject(), EVENT, regime(), bundle(own=good_cell(layer=REAL)), config)
    assert real["upper_bound"] is None and "upper_bound" not in live_verdict.hold_figures(real)


def test_stage_and_proof_lines_say_upper_bound(cfg):  # noqa: F811
    """T-3009 (owner decision 6 Nov 2026) changed the verdict side: a modelled backtest now counts after the haircut
    (test_t3009_modelled_haircut); the T-2997 label still follows the line."""
    key = ("INTRADAY_BREAKDOWN", "BUY", "OPTION")
    modelled = [{"family": "INTRADAY_BREAKDOWN", "side": "PE", "trades": 800, "expectancy_rs": 250.0,
                 "upper_bound": model_bound.upper_bound(COMMITTED_LAYER, BENCH)}]
    plain = [{k: v for k, v in modelled[0].items() if k != "upper_bound"}]
    good = {key: with_days({"n": 40, "mean_net_rupees": 300.0, "mean_net_r": 0.2})}
    with_label, without = (card_readiness.type_proof(key, good, f, cfg) for f in (modelled, plain))
    assert with_label["proven"] and without["proven"]                  # +250 stays positive after the ₹180 haircut
    assert with_label["line"] == (f"{without['line']}".replace("backtest +₹250 per trade", "backtest (modelled prices, "
                                  "₹180/trade haircut) supports it: +₹70 per trade after the haircut") + f". {WORDS}")
    backtested = L.stage(key, modelled, {}, cfg)
    assert backtested["state"] == L.BACKTESTED and backtested["text"].endswith(f"no paper idea yet. {WORDS}")
    assert L.stage(key, plain, {}, cfg)["text"].endswith("no paper idea yet")

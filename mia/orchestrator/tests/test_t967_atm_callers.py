"""T-967: the remaining ATM-strike copies call the one rule (insight_data.options.atm_strike: an exact midpoint goes
to the higher strike). They used Python round() (half-to-even), so 22525 on a 50 grid gave 22500 (450.5 -> 450)."""
from __future__ import annotations

import inspect
from datetime import date, datetime
from pathlib import Path

import yaml

from orchestrator import option_guide as og
from orchestrator.tests.test_option_guide import DAY, NOW, chain_fixture, cfg
from replay_lab.backtest import engine
from signal_engine import validation as v
from signal_engine.bars import IST

MIA = Path(__file__).resolve().parents[2]


def test_option_guide_fallback_atm_ties_to_the_higher_strike():
    chain = chain_fixture()
    chain.pop("atm_strike")                       # no recorded ATM: the guide derives it from the spot
    chain["spot_price"] = 22525.0                 # exactly between 22500 and 22550
    g = og.build_guide(chain, symbol="NIFTY", direction="BUY", entry=22525.0, stop=22425.0, now=NOW, cfg=cfg(),
                       day=DAY)
    assert g["atm_strike"] == 22550.0             # old: round(450.5) * 50 = 22500


def test_backtest_modelled_strike_grid_centres_on_the_same_rule():
    model = {**yaml.safe_load((MIA / "config" / "backtest.yaml").read_text(encoding="utf-8"))["engine"]["modelled"],
             "strikes_each_side": 0}
    contracts = engine.modelled_contracts("AAA", date(2026, 10, 1), 1012.5, 5.0, 100, model)
    assert {c.strike for c in contracts} == {1015.0}      # old: round(202.5) * 5 = 1010
    contracts = engine.modelled_contracts("NIFTY", date(2026, 10, 1), 24525.0, 50.0, 75, model)
    assert {c.strike for c in contracts} == {24550.0}


def test_signal_engine_validation_strike_ties_to_the_higher_strike(monkeypatch):
    bt = yaml.safe_load((v.CONFIG_DIR / "backtest.yaml").read_text(encoding="utf-8"))
    costs = yaml.safe_load((v.CONFIG_DIR / "costs.yaml").read_text(encoding="utf-8"))
    om = v.OptionModel(bt, costs)
    seen = []
    real = v.bs_price
    monkeypatch.setattr(v, "bs_price", lambda spot, strike, *a: seen.append(strike) or real(spot, strike, *a))
    monkeypatch.setattr(v, "nice_step", lambda value: 5.0)        # a 5-point grid around the 1012.5 entry
    closes = [1000.0 + 8 * ((-1) ** i) + i for i in range(30)]
    om.trade("AAA", date(2026, 10, 1), closes, datetime(2026, 10, 1, 10, 0, tzinfo=IST), "CE", 1012.5, 1020.0, 30)
    assert seen and set(seen) == {1015.0}                          # old: 1010.0


def test_signal_engine_mirror_matches_the_one_rule_everywhere():
    from insight_data.options import atm_strike
    for step in (0.5, 2.5, 5.0, 10.0, 50.0, 100.0):
        for i in range(400):
            spot = 100.0 + i * step / 4          # grid points, quarter points and exact midpoints
            assert v.atm_strike(spot, step) == atm_strike(spot, step), (spot, step)


def test_nifty_pipeline_uses_the_one_rule():
    from orchestrator import pipeline
    source = inspect.getsource(pipeline)
    assert "round(tech.close / step)" not in source
    assert "one_atm_strike(tech.close, step)" in source

"""T-2788: one Black-Scholes price, one normal CDF and one implied-volatility solver in the trading code.

market-data's option chain (market_data.options.bs_price / implied_volatility / _norm_cdf) and the idea engine
(ideas.ideas.options.bs_price / bs_delta / _norm_cdf) each carried their own copy of the formulas the shared option
facts (core/shared/contracts/option_facts.py) already owned, so a fix in one never reached the others. Every caller
now imports the shared copy; no module of core defines another.

PENDING lists the copies a separate deploy lane still holds (the collector deploys only off-market on its own ticket).
It only shrinks: an entry whose copy is gone fails, so it is deleted with the copy."""
from __future__ import annotations

import ast

from .index import ROOT

OWNER = "core/shared/contracts/option_facts.py"
NAMES = {"bs_price", "bs_delta", "bs_gamma", "implied_vol", "implied_volatility", "_norm_cdf", "_ncdf", "_cdf",
         "norm_cdf"}
PENDING = {
    ("core/collector/validation.py", "bs_price"): "collector lane: repoint to option_facts on the collector ticket",
    ("core/collector/validation.py", "_ncdf"): "collector lane: the normal CDF of that bs_price copy",
}


def _definitions() -> set[tuple[str, str]]:
    found = set()
    for path in (ROOT / "core").rglob("*.py"):
        rel = path.relative_to(ROOT).as_posix()
        if "/tests/" in f"/{rel}" or rel == OWNER or "node_modules" in path.parts:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in tree.body:
            if isinstance(node, ast.FunctionDef) and node.name in NAMES:
                found.add((rel, node.name))
    return found


def test_black_scholes_is_defined_only_by_the_shared_option_facts():
    found = _definitions()
    assert sorted(found - set(PENDING)) == []
    assert sorted(set(PENDING) - found) == [], "a pending copy is gone: delete its PENDING entry"


def test_chain_iv_uses_the_one_solver_and_keeps_its_band():
    from shared.contracts import option_facts
    from market_data import options

    years = 7 / 365
    price = option_facts.bs_price(25000, 25200, years, 0.14, options.RISK_FREE_RATE, "CE")
    assert options.chain_iv(price, 25000, 25200, years, True) == 14.0
    # a price only a vol above the trading default (300 %) explains still gets its chain IV (band 0.5 % to 500 %)
    wild = option_facts.bs_price(25000, 25200, years, 4.0, options.RISK_FREE_RATE, "PE")
    assert option_facts.implied_vol(wild, 25000, 25200, years, options.RISK_FREE_RATE, "PE") is None
    assert options.chain_iv(wild, 25000, 25200, years, False) == 400.0
    assert options.chain_iv(0, 25000, 25200, years, True) is None

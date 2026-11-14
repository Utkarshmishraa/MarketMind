"""T-3526: contract selection beyond the first OTM strike as NOT CERTIFIED research rows (UNAVAILABLE, never run) and
the pure chain filter they define (backtest/tools/contract_selection_rules.py)."""
from __future__ import annotations

from datetime import date, datetime

import pytest

from backtest import research_rules as rr
from backtest.tools import contract_selection_rules as cs
from shared.session import IST

NOW = datetime(2026, 11, 16, 10, 0, tzinfo=IST)
NEAR, FAR = date(2026, 11, 23), date(2026, 12, 29)


def row(strike, ltp, iv, oi=400_000, bid=None, ask=None, expiry=NEAR):
    return {"strike": strike, "option_type": "CE", "expiry": expiry, "ltp": ltp, "iv": iv, "oi": oi, "lot_size": 500,
            "bid": ltp - 0.1 if bid is None else bid, "ask": ltp + 0.1 if ask is None else ask}


CHAIN = [row(1480, 32.0, 0.24), row(1500, 18.0, 0.22), row(1520, 9.0, 0.23), row(1560, 2.0, 0.30, oi=20_000),
         row(1500, 40.0, 0.22, expiry=FAR)]


def test_the_rows_are_registered_not_certified_and_unavailable():
    rows = {r["name"]: r for r in rr.load_registry()["rules"] if r["ticket"] == "T-3526"}
    assert set(rows) == {"CONTRACT_DELTA_BAND", "CONTRACT_DTE_BAND", "CONTRACT_PREMIUM_BAND", "CONTRACT_LIQUIDITY",
                         "CONTRACT_IV_VS_ATM"}
    for r in rows.values():
        assert r["status"] == "NOT CERTIFIED" and r["unavailable"] and r["params"]["filter"] in cs.FILTERS
        rr.check_row(r)
        assert rr.declared_tries(r) == [("contract_filter", "primary")]
    with pytest.raises(RuntimeError):
        cs.research_rule(None)


def test_a_bad_filter_row_is_refused():
    with pytest.raises(rr.RegistryError):
        rr.check_row({"name": "CONTRACT_X", "detector": "backtest.tools.contract_selection_rules:research_rule",
                      "params": {"filter": "gamma", "gamma": {"max": 1}}})


def test_dte_premium_liquidity_iv_and_delta_filters():
    keep = lambda params: [(r["strike"], r["expiry"]) for r in cs.select(CHAIN, underlying="RELIANCE", spot=1505,
                                                                          option_type="CE", now=NOW,
                                                                          params=params, rate=0.055)["kept"]]
    assert (1500, FAR) not in keep({"dte": {"min_sessions": 3, "max_sessions": 20}})
    assert keep({"premium": {"min": 5, "max": 35}}) == [(1500, NEAR), (1520, NEAR), (1480, NEAR)]
    assert (1560, NEAR) not in keep({"liquidity": {"min_oi_lots": 100, "max_spread_pct": 2.0}})
    assert (1560, NEAR) not in keep({"iv": {"max_vs_atm": 1.15}})
    deltas = keep({"delta": {"min": 0.35, "max": 0.60}})
    assert (1500, NEAR) in deltas and (1560, NEAR) not in deltas and (1480, NEAR) not in deltas


def test_dropped_rows_say_why():
    out = cs.select(CHAIN, underlying="RELIANCE", spot=1505, option_type="CE", now=NOW, params={"premium": {"min": 5}}, rate=0.055)
    assert out["dropped"] == [{"strike": 1560, "expiry": NEAR, "reason": "premium: 2.0 outside {'min': 5}"}]

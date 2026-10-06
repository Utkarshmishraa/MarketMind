"""T-323: computed risk-budget display. Information only; enforcement is untouched."""
from __future__ import annotations

import asyncio

import pytest

from orchestrator import risk_budget as rb

RISK = {}   # T-362 / D-006: risk.yaml holds no personal limit; the ceilings below are the ADVISORY guardrails
GUARD_ON = {"enabled": True, "per_trade_loss_rupees": 1500, "daily_loss_rupees": 2500, "trades_per_day": 5,
            "cooldown_after_loss_minutes": 30}


@pytest.fixture(autouse=True)
def advisory_guardrails_on(monkeypatch):
    """These display tests use the user's guardrail values as the advisory ceilings (switched on for the test)."""
    from orchestrator import guardrails
    monkeypatch.setattr(guardrails, "load", lambda path=None: dict(GUARD_ON))
CFG = {"max_capital_per_trade_pct": 100, "max_capital_per_trade_pct_max": 100, "risk_pct": 1.0, "risk_pct_min": 0.5, "risk_pct_max": 2.0, "daily_limit_r": 3, "confirmed_by_user": False,
       "allowance": {"include_costs": False, "include_slippage": False},
       "expectancy": {"wilson_z": 1.96, "kelly_fraction": 0.25}}


def test_unknown_equity_is_null_never_guessed():
    eq, src, note = rb.resolve_equity(CFG)
    assert eq is None and src == "UNKNOWN" and "unknown" in note.lower()
    b = rb.build_budget(CFG, RISK, eq, src, note)
    assert b["one_r"] is None and b["daily_limit_rupees"] is None
    assert b["effective_per_trade"] == 1500 and b["effective_daily"] == 2500
    assert b["confirmed"] is False and b["enforced"] is False


def test_effective_is_the_lower_of_calculated_and_ceiling():
    b = rb.build_budget(CFG, RISK, 100000, "MANUAL")      # 1R = 1000 < 1500; 3R = 3000 > 2500
    assert b["one_r"] == 1000 and b["daily_limit_rupees"] == 3000
    assert b["effective_per_trade"] == 1000 and b["effective_daily"] == 2500
    b = rb.build_budget(CFG, RISK, 500000, "MANUAL")      # 1R = 5000: the ceiling binds
    assert b["effective_per_trade"] == 1500 and any("guardrail is the lower" in n for n in b["notes"])
    assert b["ceilings"]["enforcement"] == "ADVISORY" and b["ceilings"]["source"] == "config/guardrails.yaml"


def test_guardrails_off_means_no_ceiling_and_the_calculated_value_alone(monkeypatch):
    from orchestrator import guardrails
    monkeypatch.setattr(guardrails, "load", lambda path=None: {"enabled": False})
    b = rb.build_budget(CFG, RISK, 500000, "MANUAL")
    assert b["ceilings"]["per_trade"] is None and b["effective_per_trade"] == 5000


def test_risk_pct_clamped_and_noted():
    b = rb.build_budget({**CFG, "risk_pct": 5}, RISK, 100000)
    assert b["risk_pct"] == 2.0 and b["one_r"] == 2000 and any("outside" in n for n in b["notes"])


def test_confirmed_only_when_exactly_true():
    assert rb.build_budget({**CFG, "confirmed_by_user": "yes"}, RISK, 1)["confirmed"] is False
    assert rb.build_budget({**CFG, "confirmed_by_user": True}, RISK, 1)["confirmed"] is True


def test_equity_sources():
    assert rb.resolve_equity({"equity": {"manual_rupees": 250000}})[:2] == (250000.0, "MANUAL")
    assert rb.resolve_equity({}, {"availableCash": 90000, "utilizedMargin": 10000})[:2] == (100000.0, "FUNDS_ENDPOINT")
    assert rb.resolve_equity({}, {"availableCash": "x"})[0] is None
    assert rb.resolve_equity({}, [1])[0] is None


def test_required_rr_and_kelly():
    assert rb.required_reward_risk(0.5) == 1.0
    assert rb.required_reward_risk(None) is None
    assert rb.kelly(0.278, 1.0) == 0.0                 # negative edge -> size zero
    assert rb.kelly(0.6, 1.0) == pytest.approx(0.2)
    assert rb.kelly(0.6, 1.0, 0.25) == pytest.approx(0.05)
    assert rb.kelly(None, 1.0) is None


def test_wilson_lower_below_point_estimate():
    lb = rb.wilson_lower(0.5, 100, 1.645)
    assert 0.4 < lb < 0.5 and rb.wilson_lower(0.5, 0, 1.645) is None


def test_lots_fit_and_does_not_fit_without_tightening_stop():
    b = rb.build_budget(CFG, RISK, 100000)             # budget 1000
    ok = rb.idea_sizing(b, CFG, entry=100, stop=95, lot_size=100)      # loss/lot 500 -> 2 lots
    assert ok["lots_that_fit"] == 2 and ok["fit"] == "FITS" and ok["loss_per_lot_at_stop"] == 500
    no = rb.idea_sizing(b, CFG, entry=100, stop=80, lot_size=100)      # 2000/lot
    assert no["lots_that_fit"] == 0 and no["fit"] == "DOES_NOT_FIT"
    assert any("never tightened" in n for n in no["notes"])


def test_costs_and_slippage_reduce_lots():
    cfg = {**CFG, "allowance": {"include_costs": True, "include_slippage": True}}
    b = rb.build_budget(cfg, RISK, 100000)
    r = rb.idea_sizing(b, cfg, entry=100, stop=95, lot_size=100)
    assert r["costs_per_lot"] > 0 and r["slippage_per_lot"] > 0
    assert r["loss_per_lot_all_in"] > r["loss_per_lot_at_stop"]
    r2 = rb.idea_sizing(b, cfg, entry=100, stop=99.5, lot_size=100, kind="EQUITY")
    assert r2["costs_per_lot"] is None and any("option buying only" in n for n in r2["notes"])


def test_required_rr_only_with_hit_rate_and_negative_edge_kelly_zero():
    b = rb.build_budget(CFG, RISK, 100000)
    none = rb.idea_sizing(b, CFG, entry=100, stop=95, lot_size=100, target1=110)
    assert none["required_reward_risk"] is None and none["kelly_full"] is None
    neg = rb.idea_sizing(b, CFG, entry=100, stop=95, lot_size=100, target1=105, t1_rate=0.278, n=200)
    assert neg["required_reward_risk"] > 1.0 and neg["kelly_full"] == 0.0 and neg["reward_risk_t1"] == 1.0
    pos = rb.idea_sizing(b, CFG, entry=100, stop=95, lot_size=100, target1=115, hit_rate_lb=0.5)
    assert pos["required_reward_risk"] == 1.0 and pos["kelly_full"] == pytest.approx(0.3333, abs=1e-3)


def test_missing_inputs_do_not_compute():
    r = rb.idea_sizing(rb.build_budget(CFG, RISK, None), CFG, entry=None, stop=95, lot_size=100)
    assert r["lots_that_fit"] is None and r["fit"] is None


def test_router_endpoints(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from orchestrator.risk_budget_router import build_router
    monkeypatch.setattr(rb, "load_config", lambda path=None: {**CFG, "equity": {"manual_rupees": 100000}})
    app = FastAPI()
    app.include_router(build_router())
    c = TestClient(app)
    body = c.get("/api/orchestrator/risk-budget").json()
    assert body["one_r"] == 1000 and body["confirmed"] is False and body["enforced"] is False
    assert body["ceilings"]["per_trade"] == 1500
    s = c.post("/api/orchestrator/risk-budget/size", json={"entry": 100, "stop": 95, "lot_size": 100}).json()
    assert s["lots_that_fit"] == 2


def test_router_ignores_non_loopback_funds_url():
    from orchestrator.risk_budget_router import _fetch
    assert asyncio.run(_fetch({"equity": {"source_url": "https://example.com/funds"}})) is None


def test_no_order_calls_in_module():
    import inspect
    text = inspect.getsource(rb)
    assert not any(w in text for w in ("place_order", "modify_order", "cancel_order"))


def test_capital_cap_default_4_percent_and_clamped():
    cfg = {k: v for k, v in CFG.items() if not k.startswith("max_capital")}
    b = rb.build_budget(cfg, RISK, 100000)
    assert b["max_capital_per_trade_pct"] == 4.0 and b["max_capital_per_trade_rupees"] == 4000
    assert b["risk_pct"] == 1.0                      # a capital cap is not a risk percent
    b = rb.build_budget({**cfg, "max_capital_per_trade_pct": 25, "max_capital_per_trade_pct_max": 20}, RISK, 100000)
    assert b["max_capital_per_trade_pct"] == 20 and any("max_capital" in n for n in b["notes"])
    assert rb.build_budget(cfg, RISK, None)["max_capital_per_trade_rupees"] is None


def test_capital_binds_and_shows_notional_when_zero_lots_fit():
    cfg = {k: v for k, v in CFG.items() if not k.startswith("max_capital")}
    b = rb.build_budget(cfg, RISK, 100000)           # capital cap 4000, 1R 1000
    r = rb.idea_sizing(b, cfg, entry=100, stop=99, lot_size=100)     # notional 10000; risk 100 -> 10 lots by risk
    assert r["lots_that_fit_by_risk"] == 10 and r["lots_that_fit_by_capital"] == 0
    assert r["lots_that_fit"] == 0 and r["fit"] == "DOES_NOT_FIT" and r["binding"] == "capital"
    assert r["one_lot_notional"] == 10000
    r = rb.idea_sizing(b, cfg, entry=10, stop=9, lot_size=100)       # notional 1000 -> 4 by capital, 10 by risk
    assert r["lots_that_fit"] == 4 and r["binding"] == "capital"
    r = rb.idea_sizing(b, cfg, entry=10, stop=5, lot_size=100)       # risk 500/lot -> 2; capital 4 -> risk binds
    assert r["lots_that_fit"] == 2 and r["binding"] == "risk"


def test_ceiling_binding_reported():
    b = rb.build_budget(CFG, RISK, 500000)           # 1R 5000 > ceiling 1500
    r = rb.idea_sizing(b, CFG, entry=100, stop=95, lot_size=100)
    assert r["binding"] == "ceiling" and r["lots_that_fit"] == 3


# -- committee follow-up: additive sizing block on a pending entry card --------------------------------------------
def _budget(equity=100000):
    cfg = {**CFG, "risk_pct": 2.0, "confirmed_by_user": True, "max_capital_per_trade_pct": 4, "max_capital_per_trade_pct_max": 30}
    return cfg, rb.build_budget(cfg, RISK, equity, "MANUAL")


def test_item_sizing_option_card_shows_lots_by_risk_capital_and_binding():
    cfg, b = _budget(1000000)      # 1R = 20000 -> ceiling 1500 binds; capital cap 40000
    s = rb.item_sizing(b, cfg, {"kind": "OPTION", "entry": 100.0, "stop": 90.0, "targets": [120.0],
                                "contract": {"lot_size": 50}})
    assert s["unit"] == "lots" and s["information_only"] and s["enforced"] is False
    assert s["lots_that_fit_by_risk"] == 3 and s["lots_that_fit_by_capital"] == 8    # 1500//500, 40000//5000
    assert s["binding"] == "ceiling" and s["one_lot_notional"] == 5000.0 and s["fit"] == "FITS"
    assert "advisory" in s["decides"]


def test_item_sizing_does_not_fit_has_a_reason_and_unknown_equity_gives_nulls():
    cfg, b = _budget(1000000)
    s = rb.item_sizing(b, cfg, {"kind": "OPTION", "entry": 100.0, "stop": 40.0, "contract": {"lot_size": 50}})
    assert s["fit"] == "DOES_NOT_FIT" and any("skip it" in n for n in s["notes"])
    cfg, unknown = _budget(None)
    s = rb.item_sizing(unknown, cfg, {"kind": "OPTION", "entry": 100.0, "stop": 90.0, "contract": {"lot_size": 50}})
    assert s["lots_that_fit_by_capital"] is None and "equity unknown" in s["reason"]


def test_item_sizing_missing_lot_size_or_levels_is_null_with_a_reason_and_equity_is_in_shares():
    cfg, b = _budget()
    s = rb.item_sizing(b, cfg, {"kind": "OPTION", "entry": 100.0, "stop": 90.0, "contract": {}})
    assert s["fit"] is None and s["reason"]
    eq = rb.item_sizing(b, cfg, {"kind": "EQUITY", "entry": 100.0, "stop": 96.0})
    assert eq["unit"] == "shares" and eq["lots_that_fit_by_capital"] == 40


def test_item_sizing_required_reward_risk_comes_from_the_backtest_lower_bound():
    cfg, b = _budget()
    bt = {"status": "OK", "layers": {"a": {"symbol": {"development": {"t1_rate": 0.5, "n": 100}}},
                                     "b": {"symbol": {"development": {"t1_rate": 0.9, "n": 5}}}}}
    s = rb.item_sizing(b, cfg, {"kind": "EQUITY", "entry": 100.0, "stop": 96.0, "targets": [108.0]}, bt)
    assert 0.39 < s["hit_rate_lb"] < 0.41 and s["required_reward_risk"] > 1.4      # the n=100 layer, Wilson lower bound
    none = rb.item_sizing(b, cfg, {"kind": "EQUITY", "entry": 100.0, "stop": 96.0}, {"status": "MISSING"})
    assert none["required_reward_risk"] is None

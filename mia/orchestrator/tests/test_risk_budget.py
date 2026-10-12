"""T-323 / T-400: computed risk-budget display. Information only; nothing is enforced and there is no rupee ceiling."""
from __future__ import annotations

import asyncio

import pytest

from orchestrator import daily_budget, risk_budget as rb

CFG = {"max_capital_per_trade_pct": 100, "risk_pct": 1.0, "daily_limit_r": 3, "confirmed_by_user": False,
       "allowance": {"include_costs": False, "include_slippage": False},
       "expectancy": {"wilson_z": 1.96, "kelly_fraction": 0.25},
       "recommended": {"risk_pct": {"range": [0.5, 1.0], "sources": ["L2", "L3"]},
                       "daily_limit_r": {"range": [2, 3], "sources": ["L13"]}}}


def cap(base, live=1_000_000.0):
    return {"base": base, "source": "KITE_MARGINS", "as_of": "2026-10-08T09:02:00+05:30", "live_cash": live,
            "unavailable": {} if base else {"base": "Kite margins not read yet today"}, "notes": []}


def day(budget):
    return daily_budget.compute(budget.get("one_r"), budget.get("daily_limit_r"), [], {}, None)


def test_unknown_capital_is_null_never_guessed():
    b = rb.build_budget(CFG, None, "Kite margins unavailable: Athena unreachable (ConnectError)")
    assert b["one_r"] is None and b["daily_budget_rupees"] is None and b["equity"] is None
    assert "Athena unreachable" in b["unavailable"]["one_r"]
    assert b["confirmed"] is False and b["enforced"] is False
    assert "ceilings" not in b and "effective_per_trade" not in b and "effective_daily" not in b


def test_one_r_and_daily_budget_are_computed_with_no_ceiling():
    b = rb.build_budget(CFG, cap(100000.0))
    assert b["one_r"] == 1000 and b["daily_budget_rupees"] == 3000 and b["daily_budget_pct_of_base"] == 3.0
    b = rb.build_budget(CFG, cap(500000.0))      # the old code capped this at the guardrail test value
    assert b["one_r"] == 5000 and b["daily_budget_rupees"] == 15000


def test_risk_pct_outside_the_range_is_shown_as_set_never_clamped():
    """T-400.2: the old code clamped 5 to 2.0 'for display'; now the user's setting is shown with a warning."""
    b = rb.build_budget({**CFG, "risk_pct": 2.5}, cap(300000.0))
    assert b["risk_pct"] == 2.5 and b["one_r"] == 7500 and any("outside the recommended range" in n for n in b["notes"])
    assert b["your_setting"]["risk_pct"] == "your setting: 2.5 % (recommended 0.5-1 %, sources L2 L3)"


@pytest.mark.parametrize("key", ["risk_pct", "daily_limit_r", "max_capital_per_trade_pct"])
def test_missing_settings_give_unavailable_never_an_invented_default(key):
    """T-400.2: the old code showed risk_pct 1.0, daily 3 R and capital 4 % when the setting was missing."""
    cfg = {k: v for k, v in CFG.items() if k != key}
    b = rb.build_budget(cfg, cap(300000.0))
    assert key in b["unavailable"]
    if key == "risk_pct":
        assert b["one_r"] is None and b["risk_pct"] is None
    if key == "daily_limit_r":
        assert b["daily_budget_rupees"] is None and b["one_r"] == 3000
    if key == "max_capital_per_trade_pct":
        assert b["max_capital_per_trade_rupees"] is None


def test_confirmed_only_when_exactly_true():
    assert rb.build_budget({**CFG, "confirmed_by_user": "yes"}, cap(1.0))["confirmed"] is False
    assert rb.build_budget({**CFG, "confirmed_by_user": True}, cap(1.0))["confirmed"] is True


def test_lots_fit_and_does_not_fit_without_tightening_stop():
    b = rb.build_budget(CFG, cap(100000.0))      # 1R 1000
    r = rb.idea_sizing(b, CFG, entry=100, stop=95, lot_size=100, kind="OPTION", daily=day(b),
                       costs=rb.load_costs())    # costs and slippage switched off in CFG: all-in = gross
    assert r["loss_per_lot_at_stop"] == 500 and r["lots_that_fit_by_risk"] == 2
    r = rb.idea_sizing(b, CFG, entry=100, stop=80, lot_size=100, kind="OPTION", daily=day(b))
    assert r["lots_that_fit"] == 0 and r["fit"] == "DOES_NOT_FIT"
    assert any("never tightened" in n for n in r["notes"])


def test_costs_and_slippage_reduce_lots():
    cfg = {**CFG, "allowance": {"include_costs": True, "include_slippage": True}}
    b = rb.build_budget(cfg, cap(1_000_000.0))   # 1R 10,000
    r = rb.idea_sizing(b, cfg, entry=100, stop=95, lot_size=50, kind="OPTION", daily=day(b))
    assert r["costs_per_lot"] > 0 and r["slippage_per_lot"] > 0
    assert r["loss_per_lot_all_in"] == round(250 + r["costs_per_lot"] + r["slippage_per_lot"], 2)
    assert r["lots_that_fit_by_risk"] == int(10000 // r["loss_per_lot_all_in"])


def test_required_rr_only_with_hit_rate_and_negative_edge_kelly_zero():
    b = rb.build_budget(CFG, cap(100000.0))
    none = rb.idea_sizing(b, CFG, entry=100, stop=95, lot_size=100, target1=110, daily=day(b))
    assert none["required_reward_risk"] is None and none["kelly_full"] is None
    neg = rb.idea_sizing(b, CFG, entry=100, stop=95, lot_size=100, target1=105, t1_rate=0.278, n=200, daily=day(b))
    assert neg["required_reward_risk"] > 1.0 and neg["kelly_full"] == 0.0 and neg["reward_risk_t1"] == 1.0
    pos = rb.idea_sizing(b, CFG, entry=100, stop=95, lot_size=100, target1=115, hit_rate_lb=0.5, daily=day(b))
    assert pos["required_reward_risk"] == 1.0 and pos["kelly_full"] == pytest.approx(0.3333, abs=1e-3)


def test_missing_inputs_do_not_compute():
    r = rb.idea_sizing(rb.build_budget(CFG, None), CFG, entry=None, stop=95, lot_size=100)
    assert r["lots_that_fit"] is None and r["fit"] == "UNAVAILABLE"


def _router_client(monkeypatch, margins):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from orchestrator import capital_snapshot, risk_budget_router as rbr
    capital_snapshot.bind(None)
    capital_snapshot.reset_memory()
    monkeypatch.setattr(rb, "load_config", lambda path=None: {**CFG, "equity": {"source_url": "http://127.0.0.1:9/x",
                                                                               "collateral_in_opening_balance": "EXCLUDED"}})

    async def fake(cfg):
        return (margins, None) if margins else (None, "Kite margins unavailable: Kite session not valid on this machine today")
    monkeypatch.setattr(rbr, "fetch_margins", fake)

    async def legs(url):
        return [], None
    monkeypatch.setattr(rbr, "fetch_legs", legs)
    app = FastAPI()
    app.include_router(rbr.build_router())
    return TestClient(app)


def test_router_endpoints(monkeypatch):
    from datetime import datetime, timezone
    from orchestrator import capital_snapshot
    monkeypatch.setattr(capital_snapshot, "preopen_start", lambda day: datetime(2000, 1, 1).time())
    c = _router_client(monkeypatch, {"opening_balance": 100000.0, "live_balance": 90000.0, "collateral": 0.0,
                                     "fetched_at": "2026-10-08T09:05:00+05:30"})
    body = c.get("/api/orchestrator/risk-budget").json()
    assert body["one_r"] == 1000 and body["confirmed"] is False and body["enforced"] is False
    assert body["equity_source"] == "KITE_MARGINS" and body["live_cash"] == 90000.0 and "ceilings" not in body
    s = c.post("/api/orchestrator/risk-budget/size", json={"entry": 100, "stop": 95, "lot_size": 100}).json()
    assert s["lots_that_fit_by_risk"] == 2
    d = c.get("/api/orchestrator/risk-day").json()
    assert d["daily_budget"] == 3000 and d["used"] == 0 and d["one_r_available"] == 1000
    capital_snapshot.reset_memory()


def test_risk_day_uses_tracker_previous_close_reason_instead_of_no_fills():
    from orchestrator import risk_budget_router as rbr
    budget = {"one_r": 1000.0, "daily_limit_r": 3.0, "equity": 100000.0}
    legs = [{"status": "CLOSED", "name": "CARRIED CE", "realised_gross": None, "charges": None,
             "realised_reason": "previous close unavailable for carried quantity"}]
    body = rbr.day_block(budget, legs, None, rb.load_costs())
    used = body["unavailable"]["used"]
    assert "previous close unavailable for carried quantity" in used
    assert "(no fills)" not in used


def test_closed_trade_net_proxy_returns_only_tracker_net_fields(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from orchestrator import risk_budget_router as rbr

    monkeypatch.setitem(rbr._state, "tracker_url", rbr._state.get("tracker_url"))

    async def fake(url, day):
        assert url == "http://127.0.0.1:8002" and day == "2026-10-09"
        return [{"id": "carried-closed", "net_pnl": 170.0, "net_pnl_reason": None,
                 "account": "must not be returned"}], None

    monkeypatch.setattr(rbr, "fetch_closed_trade_nets", fake)
    app = FastAPI()
    app.include_router(rbr.build_router(tracker_url="http://127.0.0.1:8002"))
    body = TestClient(app).get("/api/orchestrator/personal/closed-trades?date=2026-10-09").json()
    assert body["available"] is True and body["date"] == "2026-10-09"
    assert body["items"] == [{"id": "carried-closed", "net_pnl": 170.0, "net_pnl_reason": None}]


def test_router_kite_unavailable_gives_unavailable_never_a_typed_number(monkeypatch):
    c = _router_client(monkeypatch, None)
    body = c.get("/api/orchestrator/risk-budget").json()
    assert body["one_r"] is None and "Kite" in body["unavailable"]["one_r"]


def test_router_ignores_non_loopback_funds_url():
    from orchestrator.risk_budget_router import fetch_margins
    got, why = asyncio.run(fetch_margins({"equity": {"source_url": "https://example.com/funds"}}))
    assert got is None and "loopback" in why


def test_docker_routes_validated_margins_request_to_private_athena_service(monkeypatch):
    from orchestrator import risk_budget_router as rbr
    requested = []

    class Response:
        status_code = 200
        def json(self):
            return {"source": "KITE_MARGINS", "live_balance": 12345.0, "opening_balance": 12000.0,
                    "collateral": 300.0, "fetched_at": "2026-10-13T09:02:00+05:30"}

    class Client:
        def __init__(self, **kwargs): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *args): pass
        async def get(self, url):
            requested.append(url)
            return Response()

    import httpx
    monkeypatch.setattr(httpx, "AsyncClient", Client)
    monkeypatch.setenv("MARKETMIND_DOCKER_NETWORK", "1")
    got, why = asyncio.run(rbr.fetch_margins({"equity": {"source_url": "http://127.0.0.1:8000/broker/kite/margins"}}))
    assert requested == ["http://athena:8000/broker/kite/margins"]
    assert got is not None and why is None


def test_docker_still_rejects_untrusted_configured_margins_url(monkeypatch):
    from orchestrator.risk_budget_router import fetch_margins
    monkeypatch.setenv("MARKETMIND_DOCKER_NETWORK", "1")
    got, why = asyncio.run(fetch_margins({"equity": {"source_url": "http://example.com/funds"}}))
    assert got is None and "loopback" in why


def test_no_order_calls_in_module():
    import inspect
    from orchestrator import capital_snapshot, risk_budget_router
    for mod in (rb, risk_budget_router, capital_snapshot, daily_budget):
        text = inspect.getsource(mod)
        assert not any(w in text for w in ("place_order", "modify_order", "cancel_order"))


def test_capital_binds_and_shows_notional_when_zero_lots_fit():
    cfg = {**CFG, "max_capital_per_trade_pct": 4}
    b = rb.build_budget(cfg, cap(100000.0))           # capital cap 4000, 1R 1000
    r = rb.idea_sizing(b, cfg, entry=100, stop=99, lot_size=100, daily=day(b))   # notional 10000; 10 lots by risk
    assert r["lots_that_fit_by_risk"] == 10 and r["lots_that_fit_by_capital"] == 0
    assert r["lots_that_fit"] == 0 and r["fit"] == "DOES_NOT_FIT" and r["binding"] == ["capital"]
    assert r["one_lot_notional"] == 10000
    r = rb.idea_sizing(b, cfg, entry=10, stop=9, lot_size=100, daily=day(b))     # 4 by capital, 10 by risk
    assert r["lots_that_fit"] == 4 and r["binding"] == ["capital"]
    r = rb.idea_sizing(b, cfg, entry=10, stop=5, lot_size=100, daily=day(b))     # risk 500/lot -> 2; capital 4
    assert r["lots_that_fit"] == 2 and r["binding"] == ["risk"]


# -- additive sizing block on a pending entry card --------------------------------------------------------------
def _budget(base=100000.0):
    cfg = {**CFG, "risk_pct": 2.0, "confirmed_by_user": True, "max_capital_per_trade_pct": 4}
    return cfg, rb.build_budget(cfg, cap(base) if base else None, "Kite margins not read yet today")


def test_item_sizing_option_card_shows_lots_by_risk_cash_capital_and_binding():
    cfg, b = _budget(1000000.0)      # 1R = 20000; capital cap 40000; live cash 1,000,000
    s = rb.item_sizing(b, cfg, {"kind": "OPTION", "entry": 100.0, "stop": 90.0, "targets": [120.0],
                                "contract": {"lot_size": 50}}, daily=day(b))
    assert s["unit"] == "lots" and s["information_only"] and s["enforced"] is False
    assert s["lots_that_fit_by_risk"] == 40 and s["lots_that_fit_by_capital"] == 8    # 20000//500, 40000//5000
    assert s["lots_that_fit_by_cash"] == int(1_000_000 // s["cash_per_lot"])
    assert s["binding"] == ["capital"] and s["one_lot_notional"] == 5000.0 and s["fit"] == "FITS"
    assert "advisory" in s["decides"]


def test_item_sizing_does_not_fit_has_a_reason_and_unknown_capital_gives_unavailable():
    cfg, b = _budget(100000.0)       # 1R 2,000 < 3,000 at the technical stop for one lot
    s = rb.item_sizing(b, cfg, {"kind": "OPTION", "entry": 100.0, "stop": 40.0, "contract": {"lot_size": 50}},
                       daily=day(b))
    assert s["fit"] == "DOES_NOT_FIT" and any("skip it" in n for n in s["notes"])
    cfg, unknown = _budget(None)
    s = rb.item_sizing(unknown, cfg, {"kind": "OPTION", "entry": 100.0, "stop": 90.0, "contract": {"lot_size": 50}},
                       daily=day(unknown))
    assert s["lots_that_fit"] is None and s["fit"] == "UNAVAILABLE" and "Kite margins not read yet" in s["reason"]


def test_item_sizing_missing_lot_size_or_levels_is_unavailable_and_equity_is_in_shares():
    cfg, b = _budget()
    s = rb.item_sizing(b, cfg, {"kind": "OPTION", "entry": 100.0, "stop": 90.0, "contract": {}}, daily=day(b))
    assert s["fit"] == "UNAVAILABLE" and s["reason"]
    eq = rb.item_sizing(b, cfg, {"kind": "EQUITY", "entry": 100.0, "stop": 96.0}, daily=day(b))
    assert eq["unit"] == "shares" and eq["lots_that_fit_by_capital"] == 40
    assert eq["fit"] == "UNAVAILABLE"            # equity charges and margin are not modelled: never "fits N"


def test_item_sizing_required_reward_risk_comes_from_the_backtest_lower_bound():
    cfg, b = _budget()
    backtest = {"status": "OK", "layers": {"MODELLED|5minute": {"symbol": {"development": {"t1_rate": 0.6, "n": 100}}}}}
    s = rb.item_sizing(b, cfg, {"kind": "OPTION", "entry": 100.0, "stop": 90.0, "targets": [120.0],
                                "contract": {"lot_size": 50}}, backtest, daily=day(b))
    p_lb = rb.wilson_lower(0.6, 100, 1.96)
    assert s["hit_rate_lb"] == round(p_lb, 4) and s["required_reward_risk"] == rb.required_reward_risk(p_lb)

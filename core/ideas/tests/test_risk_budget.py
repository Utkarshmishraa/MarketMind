"""T-323 / T-400: computed risk-budget display. Information only; nothing is enforced and there is no rupee ceiling."""
from __future__ import annotations

import asyncio

import pytest

from ideas import risk_budget as rb
from shared.contracts import daily_budget, risk_config

CFG = {"max_capital_per_trade_pct": 100, "risk_pct": 1.0, "daily_limit_r": 3, "confirmed_by_user": False,
       "allowance": {"include_costs": False, "include_slippage": False},
       "expectancy": {"wilson_z": 1.96},
       "recommended": {"risk_pct": {"range": [0.5, 1.0], "sources": ["L2", "L3"]},
                       "daily_limit_r": {"range": [2, 3], "sources": ["L13"]}}}


REMOVED = "removed (T-882)"


def cap(base, live=1_000_000.0):
    return {"base": base, "source": "KITE_MARGINS", "as_of": "2026-10-08T09:02:00+05:30", "live_cash": live,
            "unavailable": {} if base else {"base": "Kite margins not read yet today"}, "notes": []}


def day(budget):
    return daily_budget.compute(budget.get("one_r"), budget.get("daily_limit_r"), [], {}, None)


def test_unknown_capital_is_null_never_guessed():
    b = rb.build_budget(CFG, None, "Kite margins unavailable: MarketMind server unreachable (ConnectError)")
    assert b["one_r"] is None and b["daily_budget_rupees"] is None and b["equity"] is None
    # T-882: the base is unknown with the server reason; 1R is removed, not merely unknown
    assert "MarketMind server unreachable" in b["unavailable"]["base"] and b["unavailable"]["one_r"].startswith(REMOVED)
    assert b["confirmed"] is False and b["enforced"] is False
    assert "ceilings" not in b and "effective_per_trade" not in b and "effective_daily" not in b


def test_t882_no_one_r_daily_budget_or_capital_cap_even_with_the_old_keys_set():
    """T-882 (owner 16 Oct 2026: no personal rules): risk_pct / daily_limit_r / max_capital_per_trade_pct are ignored;
    the capital base and live cash stay as Kite facts."""
    b = rb.build_budget(CFG, cap(100000.0))
    # T-882: no 1R, daily budget or capital cap; each is reported as removed
    assert b["one_r"] is None and b["daily_budget_rupees"] is None and b["daily_budget_pct_of_base"] is None
    assert b["max_capital_per_trade_rupees"] is None
    for key in ("one_r", "daily_budget_rupees", "max_capital_per_trade_rupees"):
        assert b["unavailable"][key].startswith(REMOVED)
    assert b["equity"] == 100000.0 and b["live_cash"] == 1_000_000.0 and "ceilings" not in b


def test_t882_the_risk_pct_setting_and_recommended_ranges_are_gone():
    # T-882: the personal risk percent, its "your setting" line and the recommended ranges are removed
    b = rb.build_budget({**CFG, "risk_pct": 2.5}, cap(300000.0))
    assert (b["risk_pct"] is None and b["your_setting"] == {} and b["recommended"] == {}
            and not any("recommended range" in n for n in b["notes"]))


@pytest.mark.parametrize("key", ["risk_pct", "daily_limit_r", "max_capital_per_trade_pct"])
def test_missing_settings_give_unavailable_never_an_invented_default(key):
    """T-400.2: the old code showed risk_pct 1.0, daily 3 R and capital 4 % when the setting was missing."""
    cfg = {k: v for k, v in CFG.items() if k != key}
    b = rb.build_budget(cfg, cap(300000.0))
    # T-882: the personal setting is removed: never a default, always "removed"
    assert b[key] is None and b["unavailable"][key].startswith(REMOVED)
    assert b["one_r"] is None and b["daily_budget_rupees"] is None and b["max_capital_per_trade_rupees"] is None


def test_t882_the_confirmed_flag_is_gone():
    # T-882: there is no personal risk percent to confirm, so confirmed_by_user no longer turns anything on
    assert rb.build_budget({**CFG, "confirmed_by_user": True}, cap(1.0))["confirmed"] is False


def test_lots_fit_and_does_not_fit_without_tightening_stop():
    # T-882: lots that fit come from the Kite live cash only (option buying: floor(live cash / cash per lot))
    b = rb.build_budget(CFG, cap(100000.0, live=25000.0))
    r = rb.idea_sizing(b, CFG, entry=100, stop=95, lot_size=100, kind="OPTION", daily=day(b),
                       costs=rb.load_costs())    # costs and slippage switched off in CFG: all-in = gross
    assert r["loss_per_lot_at_stop"] == 500 and "lots_that_fit_by_risk" not in r
    assert r["cash_per_lot"] > 10000 and r["lots_that_fit_by_cash"] == int(25000 // r["cash_per_lot"]) == 2
    assert r["lots_that_fit"] == 2 and r["fit"] == "FITS" and r["binding"] == ["cash"]
    b = rb.build_budget(CFG, cap(100000.0, live=5000.0))
    r = rb.idea_sizing(b, CFG, entry=100, stop=80, lot_size=100, kind="OPTION", daily=day(b))
    assert r["lots_that_fit"] == 0 and r["fit"] == "DOES_NOT_FIT" and r["binding"] == ["cash"]
    assert r["loss_per_lot_at_stop"] == 2000          # the technical stop is kept: (100 - 80) x 100
    assert any("never tightened" in n for n in r["notes"])
    # T-882: unknown Kite live cash gives UNAVAILABLE, never a guessed count
    b = rb.build_budget(CFG, cap(100000.0, live=None))
    r = rb.idea_sizing(b, CFG, entry=100, stop=95, lot_size=100, kind="OPTION", daily=day(b))
    assert r["lots_that_fit"] is None and r["fit"] == "UNAVAILABLE" and "cash" in r["unavailable"]


def test_costs_and_slippage_are_in_the_all_in_loss_and_buy_charges_in_the_cash_per_lot():
    cfg = {**CFG, "allowance": {"include_costs": True, "include_slippage": True}}
    b = rb.build_budget(cfg, cap(1_000_000.0))
    r = rb.idea_sizing(b, cfg, entry=100, stop=95, lot_size=50, kind="OPTION", daily=day(b), symbol="ABC26NOV100CE")
    assert r["costs_per_lot"] > 0 and r["slippage_per_lot"] > 0
    assert r["loss_per_lot_all_in"] == round(250 + r["costs_per_lot"] + r["slippage_per_lot"], 2)
    # T-882: no 1R constraint; the cash fit includes the buy charges
    assert "lots_that_fit_by_risk" not in r and r["cash_per_lot"] > 5000
    assert r["lots_that_fit"] == r["lots_that_fit_by_cash"] == int(1_000_000 // r["cash_per_lot"])


def test_required_rr_only_with_hit_rate_and_no_kelly_size_suggestion():
    b = rb.build_budget(CFG, cap(100000.0))
    none = rb.idea_sizing(b, CFG, entry=100, stop=95, lot_size=100, target1=110, daily=day(b))
    assert none["required_reward_risk"] is None
    neg = rb.idea_sizing(b, CFG, entry=100, stop=95, lot_size=100, target1=105, t1_rate=0.278, n=200, daily=day(b))
    assert neg["required_reward_risk"] > 1.0 and neg["reward_risk_t1"] == 1.0
    pos = rb.idea_sizing(b, CFG, entry=100, stop=95, lot_size=100, target1=115, hit_rate_lb=0.5, daily=day(b))
    assert pos["required_reward_risk"] == 1.0
    for s in (none, neg, pos):   # T-2509: the app never suggests a size (no Kelly fraction, no alternatives)
        assert not [k for k in s if k.startswith("kelly") or k == "alternatives"]


def test_missing_inputs_do_not_compute():
    r = rb.idea_sizing(rb.build_budget(CFG, None), CFG, entry=None, stop=95, lot_size=100)
    assert r["lots_that_fit"] is None and r["fit"] == "UNAVAILABLE"


def _router_client(monkeypatch, margins):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from ideas import capital_snapshot, risk_budget_router as rbr
    capital_snapshot.bind(None)
    capital_snapshot.reset_memory()
    # G6 #7: the router reads at the wall clock; these tests check the router, not the trading-day rule
    monkeypatch.setattr(capital_snapshot, "day_answer", lambda day: True)
    monkeypatch.setattr(risk_config, "load_config", lambda path=None: {**CFG, "equity": {"source_url": "http://127.0.0.1:9/x",
                                                                               "collateral_in_opening_balance": "EXCLUDED"}})

    async def fake(cfg):
        return (margins, None) if margins else (None, "Kite margins unavailable: Kite session not valid on this machine today")
    monkeypatch.setattr(rbr, "fetch_margins", fake)

    async def positions(url):
        return {"items": []}, None
    monkeypatch.setattr(rbr, "fetch_positions", positions)
    app = FastAPI()
    app.include_router(rbr.build_router())
    return TestClient(app)


def test_router_endpoints(monkeypatch):
    from datetime import datetime, timezone
    from ideas import capital_snapshot
    monkeypatch.setattr(capital_snapshot, "preopen_start", lambda day: datetime(2000, 1, 1).time())
    c = _router_client(monkeypatch, {"opening_balance": 100000.0, "live_balance": 90000.0, "collateral": 0.0,
                                     "fetched_at": "2026-10-08T09:05:00+05:30"})
    body = c.get("/api/ideas/risk-budget").json()
    # T-882: no 1R; the base and live cash are the Kite facts
    assert body["one_r"] is None and body["equity"] == 100000.0 and body["confirmed"] is False
    assert body["enforced"] is False
    assert body["equity_source"] == "KITE_MARGINS" and body["live_cash"] == 90000.0 and "ceilings" not in body
    s = c.post("/api/ideas/risk-budget/size", json={"entry": 100, "stop": 95, "lot_size": 100}).json()
    # T-882: lots that fit by Kite live cash, none by risk
    assert "lots_that_fit_by_risk" not in s and s["lots_that_fit_by_cash"] == int(90000 // s["cash_per_lot"])
    d = c.get("/api/ideas/risk-day").json()
    # T-882: no daily budget; realised net, open risk and used are still facts
    assert d["daily_budget"] is None and d["unavailable"]["daily_budget"].startswith(REMOVED)
    assert d["used"] == 0 and d["realised_net"] == 0 and d["open_risk"] == 0 and d["one_r_available"] is None
    capital_snapshot.reset_memory()


def test_risk_day_uses_tracker_previous_close_reason_instead_of_no_fills():
    from ideas import risk_budget_router as rbr
    budget = {"one_r": 1000.0, "daily_limit_r": 3.0, "equity": 100000.0}
    legs = [{"status": "CLOSED", "name": "CARRIED CE", "realised_gross": None, "charges": None,
             "realised_reason": "previous close unavailable for carried quantity"}]
    body = rbr.day_block(budget, legs, None, __import__('option_charges').costs_on_base(rb.load_costs(), None))
    used = body["unavailable"]["used"]
    assert "previous close unavailable for carried quantity" in used
    assert "(no fills)" not in used


def test_closed_trade_net_proxy_returns_only_tracker_net_fields(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from ideas import risk_budget_router as rbr

    monkeypatch.setitem(rbr._state, "tracker_url", rbr._state.get("tracker_url"))

    async def fake(url, day):
        assert url == "http://127.0.0.1:8002" and day == "2026-10-09"
        return [{"id": "carried-closed", "net_pnl": 170.0, "net_pnl_reason": None,
                 "account": "must not be returned"}], None

    monkeypatch.setattr(rbr, "fetch_closed_trade_nets", fake)
    app = FastAPI()
    app.include_router(rbr.build_router(tracker_url="http://127.0.0.1:8002"))
    body = TestClient(app).get("/api/ideas/personal/closed-trades?date=2026-10-09").json()
    assert body["available"] is True and body["date"] == "2026-10-09"
    assert body["items"] == [{"id": "carried-closed", "net_pnl": 170.0, "net_pnl_reason": None}]


def test_router_kite_unavailable_gives_unavailable_never_a_typed_number(monkeypatch):
    c = _router_client(monkeypatch, None)
    body = c.get("/api/ideas/risk-budget").json()
    # T-882: the Kite reason is on the base and the live cash; 1R is removed
    assert body["one_r"] is None and body["equity"] is None and "Kite" in body["unavailable"]["base"]
    assert body["live_cash"] is None and "Kite" in body["unavailable"]["live_cash"]


def test_router_ignores_non_loopback_funds_url():
    from ideas.risk_budget_router import fetch_margins
    got, why = asyncio.run(fetch_margins({"equity": {"source_url": "https://example.com/funds"}}))
    assert got is None and "loopback" in why


def test_docker_routes_validated_margins_request_to_private_server_service(monkeypatch):
    from ideas import risk_budget_router as rbr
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
    got, why = asyncio.run(rbr.fetch_margins({"equity": {"source_url": "http://127.0.0.1:8000/kite/margins"}}))
    assert requested == ["http://broker:8000/kite/margins"]
    assert got is not None and why is None


def test_docker_still_rejects_untrusted_configured_margins_url(monkeypatch):
    from ideas.risk_budget_router import fetch_margins
    monkeypatch.setenv("MARKETMIND_DOCKER_NETWORK", "1")
    got, why = asyncio.run(fetch_margins({"equity": {"source_url": "http://example.com/funds"}}))
    assert got is None and "loopback" in why


def test_no_order_calls_in_module():
    import inspect
    from ideas import capital_snapshot, risk_budget_router
    for mod in (rb, risk_budget_router, capital_snapshot, daily_budget):
        text = inspect.getsource(mod)
        assert not any(w in text for w in ("place_order", "modify_order", "cancel_order"))


def test_t882_the_capital_cap_no_longer_binds():
    # T-882: a 4 % capital cap (4,000 here) used to make this 0 lots; now only the Kite cash binds
    cfg = {**CFG, "max_capital_per_trade_pct": 4}
    b = rb.build_budget(cfg, cap(100000.0))
    r = rb.idea_sizing(b, cfg, entry=100, stop=99, lot_size=100, daily=day(b))   # notional 10000
    assert ("lots_that_fit_by_capital" not in r and "capital_cap_rupees" not in r and r["binding"] == ["cash"]
            and r["fit"] == "FITS" and r["one_lot_notional"] == 10000)


# -- additive sizing block on a pending entry card --------------------------------------------------------------
def _budget(base=100000.0, live=1_000_000.0):
    cfg = {**CFG, "risk_pct": 2.0, "confirmed_by_user": True, "max_capital_per_trade_pct": 4}
    return cfg, rb.build_budget(cfg, cap(base, live) if base else None, "Kite margins not read yet today")


def test_item_sizing_option_card_shows_lots_by_cash_and_binding():
    cfg, b = _budget(1000000.0)      # live cash 1,000,000
    s = rb.item_sizing(b, cfg, {"kind": "OPTION", "entry": 100.0, "stop": 90.0, "targets": [120.0],
                                "contract": {"lot_size": 50}}, daily=day(b))
    assert s["unit"] == "lots" and s["information_only"] and s["enforced"] is False
    # T-882: no lots by risk (1R) or by capital cap; only the Kite cash fit
    assert "lots_that_fit_by_risk" not in s and "lots_that_fit_by_capital" not in s
    assert s["lots_that_fit"] == s["lots_that_fit_by_cash"] == int(1_000_000 // s["cash_per_lot"])
    assert s["binding"] == ["cash"] and s["one_lot_notional"] == 5000.0 and s["fit"] == "FITS"
    assert "advisory" in s["decides"]


def test_item_sizing_does_not_fit_has_a_reason_and_unknown_capital_gives_unavailable():
    cfg, b = _budget(100000.0, live=3000.0)   # T-882: Kite cash 3,000 < the 5,000+ one lot needs
    s = rb.item_sizing(b, cfg, {"kind": "OPTION", "entry": 100.0, "stop": 40.0, "contract": {"lot_size": 50}},
                       daily=day(b))
    assert s["fit"] == "DOES_NOT_FIT" and s["binding"] == ["cash"] and any("skip it" in n for n in s["notes"])
    cfg, unknown = _budget(None)
    s = rb.item_sizing(unknown, cfg, {"kind": "OPTION", "entry": 100.0, "stop": 90.0, "contract": {"lot_size": 50}},
                       daily=day(unknown))
    assert s["lots_that_fit"] is None and s["fit"] == "UNAVAILABLE" and "Kite margins not read yet" in s["reason"]


def test_item_sizing_missing_lot_size_or_levels_is_unavailable_and_equity_is_in_shares():
    cfg, b = _budget()
    s = rb.item_sizing(b, cfg, {"kind": "OPTION", "entry": 100.0, "stop": 90.0, "contract": {}}, daily=day(b))
    assert s["fit"] == "UNAVAILABLE" and s["reason"]
    eq = rb.item_sizing(b, cfg, {"kind": "EQUITY", "entry": 100.0, "stop": 96.0}, daily=day(b))
    # T-882: no capital-cap share count either
    assert eq["unit"] == "shares" and "lots_that_fit_by_capital" not in eq
    assert eq["fit"] == "UNAVAILABLE"            # equity charges and margin are not modelled: never "fits N"


def test_item_sizing_required_reward_risk_comes_from_the_backtest_lower_bound():
    cfg, b = _budget()
    backtest = {"status": "OK", "layers": {"MODELLED|5minute": {"symbol": {"development": {"t1_rate": 0.6, "n": 100}}}}}
    s = rb.item_sizing(b, cfg, {"kind": "OPTION", "entry": 100.0, "stop": 90.0, "targets": [120.0],
                                "contract": {"lot_size": 50}}, backtest, daily=day(b))
    p_lb = rb.wilson_lower(0.6, 100, 1.96)
    assert s["hit_rate_lb"] == round(p_lb, 4) and s["required_reward_risk"] == rb.required_reward_risk(p_lb)

"""Owner 16 Nov 2026 (Ideas redesign by alert kind): every Ideas row carries its kind (index options, stock options,
stocks, strategies and hedges), its side, its underlying and the kind's fact row, built once on the server
(ideas/desk_view_kinds.py); a stock idea says its tentative hold time from config; the view carries the kind switcher
with what each kind watches and, for a side MarketMind does not produce, the plain line instead of hiding it.

Fails on the old code: rows had no idea_kind / side / facts / hold, and the view had no ``kinds``. Every value is
SIMULATED (fixed data, no clock, no Kite, no network, no orders)."""
from __future__ import annotations

import re

from ideas import desk_view, desk_view_kinds as kinds
from ideas.ideas.equity_tenure import load_tenures, tenure_for
from ideas.ideas.lifecycle import time_limit_sessions
from shared.contracts.ideas_params import load_params

CODE = re.compile(r"\bT-\d|\b[A-Z][A-Z0-9]*_[A-Z0-9_]+\b")


def option(eid, sym, ot="CE", *, under=None, invalidation=None):
    contract = {"tradingsymbol": f"{sym}26N2525300{ot}", "display_name": f"{sym} NOV 25300 {ot} (SIMULATED)",
                "underlying": under or sym, "lot_size": 75}
    detail = {"stop": 101.25, "targets": [140.0, 160.0]}
    if invalidation:
        detail["underlying_invalidation"] = invalidation
    return {"event_id": eid, "status": "PENDING_APPROVAL", "category": "OPTION_IDEA", "segment": "FNO",
            "event_at": "2026-11-16T10:05:00+05:30", "desk_action": "TAKE", "why_take": "all checks pass",
            "liquidity": {"verdict": "OK", "bid": 120.0, "ask": 121.0, "oi_lots": 1520.4, "spread_pct": 0.84},
            "payload": {"idea_id": f"I-{eid}", "kind": "OPTION", "side": "BUY", "symbol": sym, "price": 120.5,
                        "contract": contract, "detail": detail}}


def stock(eid, sym, horizon="FLASH"):
    detail = {"stop": 1180.0, "targets": [1260.0], "trigger_level": 1198.0}
    if horizon:
        detail["horizon"] = horizon
    return {"event_id": eid, "status": "PENDING_APPROVAL", "category": "STOCK_IDEA", "segment": "STOCK",
            "event_at": "2026-11-16T10:20:00+05:30", "desk_action": "WATCH", "watch_reason": "waiting for the trigger",
            "payload": {"idea_id": f"I-{eid}", "kind": "EQUITY", "side": "BUY", "symbol": sym, "price": 1200.0,
                        "detail": detail}}


def strategy_alert():
    legs = [{"side": "SELL", "type": "PE", "lots": 1, "strike": 23500.0, "price": 60.5, "lot_size": 75},
            {"side": "BUY", "type": "PE", "lots": 1, "strike": 23300.0, "price": 30.5, "lot_size": 75},
            {"side": "SELL", "type": "CE", "lots": 1, "strike": 24500.0, "price": 55.5, "lot_size": 75},
            {"side": "BUY", "type": "CE", "lots": 1, "strike": 24700.0, "price": 25.5, "lot_size": 75}]
    idea = {"underlying": "NIFTY", "template": "IRON_CONDOR", "net": "CREDIT", "net_rupees": 4500.0, "max_loss": 10500.0,
            "max_profit": 4500.0, "legs": legs, "margin": {"state": "ok", "final": 41000.0}}
    card = {"label": "Strategy idea · NIFTY iron condor", "status": "Not certified",
            "numbers": [{"name": "Credit", "value": "₹4,500"}, {"name": "Max loss", "value": "₹10,500"}],
            "lines": ["Not takeable yet: multi-leg setups are not verified. Never an order."], "risks": [], "breakevens": []}
    return {"alert_id": "SA1", "kind": "STRATEGY_IDEA", "severity": "info", "alert_state": "OPEN", "symbol": "NIFTY",
            "fired_at": "2026-11-16T04:45:00+00:00", "alert_detail": {"card": card, "idea": idea, "takeable": False}}


def result():
    return {"as_of": "2026-11-16T05:00:00+00:00", "version": "m1",
            "queue": {"items": [option("O1", "NIFTY", "CE", invalidation=25120.0), option("O2", "PAGEIND", "PE"),
                                stock("S1", "RELIANCE"), stock("S2", "TCS", horizon=None)],
                      "blocked": [], "hard_to_exit": [], "held": [], "notices": [], "watch": [], "why_none": {}},
            "waiting": [], "active": [], "alerts": [strategy_alert()]}


WATCH = {"levels": {"NIFTY": (25400.0, 25100.0)}, "live": {"session_today": True, "picks": {
    "PAGEIND": {"call": "PE below the day low", "triggers": [{"side": "PE", "level": 31000.0, "state": "open"}],
                "price": 31200.0}}}}


def rows_by_key():
    body = desk_view.build(result(), {"version": "m1"}, watch=WATCH)
    return body, {r["key"]: r for r in body["rows"]}


def test_every_row_carries_its_kind_side_and_underlying():
    _, rows = rows_by_key()
    got = {k: (r["idea_kind"], r["side"], r["underlying"], r["underlying_kind"]) for k, r in rows.items()}
    assert got["idea:O1"] == ("index_options", "call", "NIFTY", "index")
    assert got["idea:O2"] == ("stock_options", "put", "PAGEIND", "stock")
    assert got["idea:S1"] == ("stocks", "buy", "RELIANCE", "stock")
    assert got["level:NIFTY"] == ("index_options", None, "NIFTY", "index")   # an index level watches both sides
    assert got["pick:PAGEIND"][:3] == ("stock_options", "put", "PAGEIND")   # its one level is a PE level
    strat = next(r for r in rows.values() if r["group"] == "strategy")
    assert (strat["idea_kind"], strat["side"], strat["underlying"]) == ("strategies", "credit", "NIFTY")
    # the old row contract stays for the rail and Home
    for r in rows.values():
        assert {"key", "band", "group", "label", "status", "numbers", "kind"} <= set(r)


def test_option_rows_carry_the_option_trader_fact_row():
    _, rows = rows_by_key()
    facts = {f["name"]: f["value"] for f in rows["idea:O1"]["facts"]}
    assert list(facts)[:4] == ["Contract", "Entry", "Stop", "Targets"]
    assert facts["Targets"] == "140.00 · 160.00" and facts["Spread"] == "0.8%" and facts["OI"] == "1,520 lots"
    assert facts["Risk per lot"] == "₹1,444"                       # (120.50 - 101.25) x 75
    assert facts["Cancelled if"] == "NIFTY below 25,120.00"       # a call is cancelled when the index falls through it


def test_a_stock_idea_says_its_hold_time_from_config_never_a_typed_number():
    _, rows = rows_by_key()
    sessions = time_limit_sessions("FLASH", load_params())
    tenure = tenure_for(sessions, load_tenures())
    assert rows["idea:S1"]["hold"] == f"About {tenure['min_sessions']}-{sessions} sessions ({tenure['label'].lower()})"
    facts = {f["name"]: f["value"] for f in rows["idea:S1"]["facts"]}
    assert facts["Hold"] == rows["idea:S1"]["hold"] and facts["Risk per share"] == "20.00"
    assert facts["Buy zone"] == "1,198.00 to 1,200.00"
    assert any(c["text"].startswith("Hold: About") for c in rows["idea:S1"]["chips"])
    assert rows["idea:S2"]["hold"] is None   # no horizon on the idea: nothing invented


def test_hold_words_follow_the_config_values():
    params = {"equity": {"flash": {"max_sessions": 3}, "short_term": {"max_sessions": 40}}}
    tenures = [{"id": "intraday", "label": "Intraday", "min_sessions": 1, "max_sessions": 1},
               {"id": "swing", "label": "Swing", "min_sessions": 2, "max_sessions": 10}]
    assert kinds.hold_words(stock("X", "A"), params, tenures) == "About 2-3 sessions (swing)"
    assert kinds.hold_words(stock("X", "A", "SHORT_TERM"), params, tenures) == "About up to 40 sessions"
    assert kinds.hold_words(stock("X", "A", "INTRADAY"), params, tenures) == "Same session (intraday)"


def test_a_strategy_row_says_its_legs_money_and_what_it_hedges():
    _, rows = rows_by_key()
    strat = next(r for r in rows.values() if r["group"] == "strategy")
    facts = {f["name"]: f["value"] for f in strat["facts"]}
    assert facts["You receive"] == "₹4,500" and facts["Max profit"] == "₹4,500" and facts["Max loss"] == "₹10,500"
    assert facts["Margin"] == "₹41,000" and facts["Legs"] == "4"
    assert facts["Hedge"] == "The bought calls and puts cap the loss of the sold calls and puts."
    assert len(strat["legs"]) == 4 and strat["legs"][0].startswith("Sell 1 lot 23,500 PE")


def test_the_kind_switcher_says_what_each_kind_watches_and_what_is_not_produced():
    body, _ = rows_by_key()
    cat = {k["id"]: k for k in body["kinds"]}
    assert list(cat) == ["index_options", "stock_options", "stocks", "strategies"]
    assert cat["index_options"]["covers"] == [str(r) for r in load_params()["option_lane"]["index_roots"]]
    sides = {k: {s["id"]: s for s in c["sides"]} for k, c in cat.items()}
    # owner 16 Nov 2026 ("make it work now"): option sells and hedges are produced, as experimental families
    assert sides["index_options"]["sell"]["produced"] is True
    assert sides["index_options"]["sell"]["line"] == kinds.EXPERIMENTAL_LINE
    assert sides["stock_options"]["sell"]["line"] == kinds.EXPERIMENTAL_LINE
    assert sides["strategies"]["hedge"]["produced"] is True and sides["strategies"]["hedge"]["line"] == kinds.EXPERIMENTAL_LINE
    assert sides["stocks"]["buy"]["produced"] is True and sides["stocks"]["sell"]["produced"] is False
    off = {k["id"]: {s["id"]: s for s in k["sides"]} for k in kinds.catalogue(experimental_cfg={})}
    assert off["index_options"]["sell"]["line"] == kinds.NOT_YET and off["strategies"]["hedge"]["line"] == kinds.NOT_YET


def test_no_internal_code_in_the_new_words():
    body, rows = rows_by_key()
    words = [k["watches"] for k in body["kinds"]] + [s["label"] for k in body["kinds"] for s in k["sides"]]
    words += [s["line"] for k in body["kinds"] for s in k["sides"] if s["line"]]
    for r in rows.values():
        words += [f"{f['name']} {f['value']}" for f in r.get("facts") or []] + list(r.get("legs") or [])
        words += [r["hold"]] if r.get("hold") else []
    assert words and not [w for w in words if CODE.search(w)]

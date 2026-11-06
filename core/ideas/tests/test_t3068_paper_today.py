"""T-3068 (owner 6 Nov 2026: "our system is doing paper trading in real time, why am I not seeing them anywhere?"):
GET /api/ideas/paper-today, the session's paper trades for Backtest > Paper. Old code: no such read, and no read gave
a paper trade's open value or a closed one's result after costs before the evening's build.

Every idea, price and quote is SIMULATED; no Kite, no network, no orders."""
from __future__ import annotations

from datetime import datetime, timedelta

import option_charges
from fastapi.testclient import TestClient

from ideas.api import create_app
from ideas.ideas import paper_today as pt
from ideas.ideas.series import IST
from ideas.ideas.store import IdeaStore
from ideas.paper_ledger import option_costs
from ideas.tests.test_runtime import make_settings
from ideas.tests.test_t927_ideas_desk_list import seed

NOW = datetime(2026, 11, 6, 10, 53, tzinfo=IST)
TODAY = "2026-11-06"
COSTS = option_charges.load_costs()
SYMBOL = "SIM26NOV100CE"


def idea(status="ACTIVE", **over) -> dict:
    return {"idea_id": f"i-{status}", "status": status, "symbol": "SIM", "family": "STAGED_BREAKOUT", "kind": "OPTION", "side": "BUY",
            "entry": 50.0, "leg_entry": 50.0, "entry_at": "2026-11-06 10:10:00+05:30", "stop": 40.0, "initial_stop": 40.0,
            "targets": [65.0, 70.0], "targets_hit": 0, "opened_session": TODAY, "stop_trailed": False,
            "contract": {"tradingsymbol": SYMBOL, "display_name": "SIM NOV 100 CE", "lot_size": 100, "instrument_token": 1},
            "exit_state": {"plan_close": ["2026-11-06T10:50:00+05:30", 52.0]}, "events": [], **over}


def fresh_quote(age_s=2.0, source="KITE_LIVE", bid=55.0, ltp=55.5) -> tuple:
    return ({"source": source, "timestamp": (NOW - timedelta(seconds=age_s)).isoformat(),
             "leg": {"bidprice": bid, "askPrice": 56.0, "lastPrice": ltp}}, None)


def body(items, quotes=None, costs=COSTS, quiet=False, session=TODAY):
    return pt.build_body(items, quotes or {}, session, costs, None, NOW, quiet, TODAY)


def test_an_in_trade_row_is_valued_at_the_best_bid_after_the_one_cost_call():
    out = body([idea()], {SYMBOL: fresh_quote()})
    row = out["rows"][0]
    assert row["state"] == "in_trade" and row["basis"] == "PAPER" and row["label"] == "SIM NOV 100 CE"
    assert row["price"] == {"value": 55.0, "at": (NOW - timedelta(seconds=2)).isoformat(), "basis": "BID", "stale": False}
    assert row["next_target"] == 65.0 and row["entry_at"] == "2026-11-06T10:10:00+05:30"
    cost = option_costs(50.0, 55.0, 100, COSTS, {"entry": None, "exit": 0.0}, SYMBOL, None)["total"]   # the ledger's one call
    assert row["open"]["costs_rupees"] == round(cost, 2)
    assert row["open"]["net_rupees"] == round(500.0 - cost, 2)
    assert row["open"]["net_r"] == round((500.0 - cost) / 1000.0, 2)
    assert out["open"]["net_rupees"] == row["open"]["net_rupees"] and out["open"]["stale_prices"] == 0


def test_a_closed_row_has_its_exit_reason_and_result_and_the_day_adds_them():
    stop = {"event_id": "s", "type": "STOP_HIT", "at": "2026-11-06T10:43:00+05:30", "price": 40.0}
    void = {"event_id": "v", "type": "STOP_TRAILED", "at": "2026-11-06T10:44:00+05:30", "price": 99.0, "void_reason": "late"}
    out = body([idea("CLOSED", events=[{"type": "ACTIVATED", "at": "x", "price": 50.0}, stop, void])])
    row = out["rows"][0]
    assert row["exit"] == {"price": 40.0, "at": "2026-11-06T10:43:00+05:30", "type": "STOP_HIT"}, "a voided event never counts"
    cost = option_costs(50.0, 40.0, 100, COSTS, {"entry": None, "exit": None}, SYMBOL, None)["total"]
    assert row["result"]["net_rupees"] == round(-1000.0 - cost, 2)
    assert out["closed"]["count"] == 1 and out["closed"]["net_rupees"] == row["result"]["net_rupees"]
    assert out["closed"]["average_r"] == row["result"]["net_r"] < -1.0, "costs make a full stop worse than -1 R"


def test_an_old_quote_or_no_quote_says_so_and_no_price_means_no_figure():
    old = body([idea()], {SYMBOL: fresh_quote(age_s=4000.0)})
    assert old["rows"][0]["price"]["stale"] is True and old["rows"][0]["price"]["basis"] == "LAST_TRADE"
    assert old["open"]["stale_prices"] == 1
    bar = body([idea()])["rows"][0]["price"]
    assert bar == {"value": 52.0, "at": "2026-11-06T10:50:00+05:30", "basis": "LAST_BAR", "stale": True}
    none = body([idea(exit_state={})])
    assert none["rows"][0]["price"] is None and none["rows"][0]["open"] is None
    assert none["open"] == {**none["open"], "no_price": 1, "priced": 0, "net_rupees": None}


def test_off_market_a_last_price_is_not_called_old_and_the_session_is_named():
    out = body([idea()], quiet=True, session="2026-11-05")
    assert out["rows"][0]["price"]["stale"] is False and out["in_session"] is False
    assert out["session"] == "2026-11-05" and out["is_today"] is False
    assert out["rows"][0]["carried"] is True, "opened on another day than the session shown"


def test_costs_are_never_made_up():
    unreadable = body([idea()], {SYMBOL: fresh_quote()}, costs=None)["rows"][0]["open"]
    assert unreadable["net_rupees"] is None and unreadable["cost_basis"] == pt.COSTS_UNAVAILABLE
    assert unreadable["gross_rupees"] == 500.0
    equity = body([idea(kind="EQUITY", contract=None)])
    assert equity["rows"][0]["open"]["cost_basis"] == pt.NOT_MODELLED and equity["rows"][0]["open"]["net_rupees"] is None
    assert equity["rows"][0]["open"]["gross_r"] == 0.2 and equity["open"]["priced"] == 0
    short = pt.price_result(idea(side="SELL"), 55.0, COSTS, None)
    assert short["gross_rupees"] == -500.0 and short["cost_basis"] == pt.NOT_MODELLED


def test_order_counts_and_only_paper_facts():
    rows = [idea("PENDING"), idea("APPROACHING"), idea("CANCELLED"), idea("EXPIRED"),
            idea("ACTIVE", idea_id="good", leg_entry=50.0), idea("ACTIVE", idea_id="bad", exit_state={"plan_close": ["t", 41.0]}),
            idea("ACTIVE", idea_id="none", exit_state={}),
            idea("CLOSED", idea_id="first", events=[{"type": "TIME_EXIT", "at": "2026-11-06T10:01:00+05:30", "price": 51.0}]),
            idea("CLOSED", idea_id="last", events=[{"type": "TIME_EXIT", "at": "2026-11-06T10:30:00+05:30", "price": 51.0}])]
    rows[4]["exit_state"] = {"plan_close": ["t", 60.0]}
    out = body(rows)
    assert out["counts"] == {"in_trade": 3, "closed": 2, "waiting": 2, "not_traded": 2}
    assert [r["idea_id"] for r in out["rows"]] == ["bad", "good", "none", "last", "first"], "worst first, unpriced after, newest exit"
    assert out["note"] == "Paper: no order placed"
    for row in out["rows"]:
        assert row["basis"] == "PAPER" and "approval" not in row and "position_id" not in row


def test_the_read_shares_the_desks_kept_list_and_needs_no_quote_to_answer(tmp_path, monkeypatch):
    db = tmp_path / "orchestrator.sqlite3"
    seed(db)
    with TestClient(create_app(make_settings(db, insight=False))) as client:
        listed = client.get("/api/ideas/list?mode=live&limit=400&session=latest&carry=true").json()["items"]
        builds = []
        real = IdeaStore.ideas
        monkeypatch.setattr(IdeaStore, "ideas", lambda self, *a, **k: (builds.append(1), real(self, *a, **k))[1])
        resp = client.get("/api/ideas/paper-today")
        again = client.get("/api/ideas/paper-today")
    assert resp.status_code == 200 and again.status_code == 200, resp.text
    out = resp.json()
    assert out["basis"] == "PAPER" and sum(out["counts"].values()) == len(listed)
    assert not builds, "the Desk's kept list body answers: no list build of its own"

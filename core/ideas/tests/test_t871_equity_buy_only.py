"""T-871 (owner 16 Oct 2026: "Equity should tell which stock to buy only, with SL, target and horizon").

core's equity ideas are positional (Flash 0-10 sessions, Short Term 1-3 months) and SEBI's short-selling framework
(SEBI/HO/MRD/MRD-PoD-3/P/CIR/2024/1, 5 Jan 2024: no naked short selling, delivery due at settlement) makes a carried
cash short impossible for a retail trader. So no SELL stock idea is offered anywhere (ideas, inbox, top view, picks,
Tracker handoff); the backtest keeps measuring bearish setups as research. SIMULATED fixtures; no Kite, no orders."""
from __future__ import annotations

from ideas.ideas import cash_short
from shared.contracts.ideas_params import load_params
from ideas.ideas.ranking import top_view
from ideas.tests.test_t514_cash_short_intraday import (BuySetup, D1, D2, SellSetup, _row, quiet_session, run)

LIVE = load_params()


def test_t871_config_offers_no_sell_by_default():
    assert cash_short.sell_offered(LIVE) is False                 # ideas.yaml equity.allow_sell: false
    assert cash_short.sell_offered({"equity": {}}) is False       # missing key: still no SELL (fail closed)


def test_t871_simulate_equity_emits_no_sell_by_default_and_notes_why():
    notes = []
    ideas = run(quiet_session(D1) + quiet_session(D2), [D1, D2], setups=(SellSetup, BuySetup), params=LIVE, notes=notes)
    assert [i.side for i in ideas] == ["BUY"]                       # old code: a SELL INTRADAY idea as well
    assert any(n.code == cash_short.SELL_NOT_OFFERED for n in notes)
    assert ideas[0].horizon == "FLASH" and ideas[0].stop and ideas[0].targets


def test_t871_research_override_keeps_measuring_sell():
    research = dict(LIVE, equity=dict(LIVE["equity"], allow_sell=True))
    ideas = run(quiet_session(D1) + quiet_session(D2), [D1, D2], params=research)
    assert [i.side for i in ideas] == ["SELL"] and ideas[0].horizon == cash_short.HORIZON


def test_t871_top_view_has_no_stock_sell_but_keeps_bought_puts():
    scan = {"as_of": D1.isoformat(), "buy": [], "sell": [{"symbol": "SCANNED", "side": "SELL", "score": 50}]}
    put = dict(_row("PUT", "BUY", D1, kind="OPTION"), contract={"option_type": "PE", "tradingsymbol": "X26OCT100PE"})
    view = top_view(scan, [_row("SHORT", "SELL", D1), put], 10, today=D1, allow_sell=False)
    assert view["stocks"]["sell"] == []                              # old code: SHORT and SCANNED
    assert [r["idea_id"] for r in view["sell"]] == ["PUT"]           # the bought PE (bearish direction) stays
    assert view["fno"]["puts"][0]["idea_id"] == "PUT"


def test_t871_store_never_inboxes_an_equity_sell_entry(tmp_path):
    import sqlite3
    from ideas.tests.test_t236_session_outcomes import make, store
    s = store(tmp_path)
    sell = make("SHORT", [("NEW_IDEA", "10:00", 500.0, dict(stop=515.0, targets=[485.0], reasons=["r"], horizon="INTRADAY"))], "ACTIVE",
                family="BREAKOUT", kind="EQUITY", contract=False, side="SELL", entry=500.0, stop=515.0, targets=[485.0],
                horizon="INTRADAY")
    buy = make("LONG", [("NEW_IDEA", "10:00", 500.0, dict(stop=485.0, targets=[515.0], reasons=["r"], horizon="FLASH"))], "ACTIVE",
               family="BREAKOUT", kind="EQUITY", contract=False, entry=500.0, stop=485.0, targets=[515.0], horizon="FLASH")
    s.save_ideas([sell, buy])
    with sqlite3.connect(s.database_path) as conn:
        inbox = {r[0] for r in conn.execute("SELECT json_extract(payload_json, '$.idea_id') FROM notification_inbox"
                                            " WHERE json_extract(payload_json, '$.event_type') <> 'NOT_OFFERED'")}   # T-3110
        why = dict(conn.execute("SELECT idea_id, reason FROM idea_notify_log"))
    assert "SHORT" not in inbox and "LONG" in inbox                  # old code: both reached the inbox
    assert why["SHORT"] == "sell_not_offered"
    short = next(i for i in s.ideas(events="full") if i["idea_id"] == "SHORT")
    assert [e["type"] for e in short["events"]] == ["NEW_IDEA"]          # stored as evidence, never offered

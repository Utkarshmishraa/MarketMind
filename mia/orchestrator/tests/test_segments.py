"""Stocks and F&O stay apart: inbox segment column, segmented top lists and ideas filter, stock exit cards."""
import json
import sqlite3
from datetime import date, datetime
from pathlib import Path

from fastapi.testclient import TestClient

from orchestrator.api import create_app
from orchestrator.ideas.lifecycle import open_idea, step_equity
from orchestrator.ideas.messages import render
from orchestrator.ideas.ranking import top_view
from orchestrator.ideas.series import IST
from orchestrator.ideas.store import IdeaStore
from orchestrator.inbox import Inbox, segment_of
from orchestrator.tests.test_ideas_engine import PARAMS, bar, ctx, equity_idea, option_idea
from orchestrator.tests.test_runtime import make_settings


def test_segment_rules():
    assert segment_of("STOCK_IDEA") == "STOCK"
    assert segment_of("PERSONAL_TRADE", {"kind": "EQUITY"}) == "STOCK"      # T-210 personal stock position
    assert segment_of("PERSONAL_TRADE", {"kind": "OPTION"}) == "FNO"
    assert {segment_of(c) for c in ("OPTION_IDEA", "WATCHLIST", "INDEX_PLAN")} == {"FNO"}
    assert segment_of("TRADE", {"underlying": "NIFTY"}) == "FNO"
    assert segment_of("TRADE", {"kind": "EQUITY"}) == "STOCK"


def test_existing_inbox_rows_are_backfilled_and_filterable(tmp_path: Path):
    path = tmp_path / "old.db"
    with sqlite3.connect(path) as conn:  # the schema before the segment column existed
        conn.execute("""CREATE TABLE notification_inbox (event_id TEXT PRIMARY KEY, received_at TEXT NOT NULL,
            event_at TEXT, source TEXT NOT NULL, category TEXT NOT NULL, symbol TEXT, test INTEGER NOT NULL,
            title TEXT NOT NULL, message TEXT NOT NULL, payload_json TEXT NOT NULL, status TEXT NOT NULL,
            decided_at TEXT, decision_note TEXT, forwarded_at TEXT, forward_status TEXT)""")
        for event_id, category in (("s1", "STOCK_IDEA"), ("o1", "OPTION_IDEA"), ("w1", "WATCHLIST")):
            conn.execute("INSERT INTO notification_inbox VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                         (event_id, "2026-10-01T05:00:00+00:00", None, "IDEAS", category, "X", 0, "t", "m",
                          json.dumps({}), "PENDING_APPROVAL", None, None, None, None))
    inbox = Inbox(path)
    inbox.initialize()
    inbox.accept(event_id="t1", source="TRACKER", category="TRADE", title="t", message="m", payload={"underlying": "NIFTY"})
    assert [i["event_id"] for i in inbox.items(segment="STOCK")] == ["s1"]
    assert {i["event_id"] for i in inbox.items(segment="FNO")} == {"o1", "w1", "t1"}
    assert inbox.pending_by_segment() == {"STOCK": 1, "FNO": 3}
    assert {i["segment"] for i in inbox.items()} == {"STOCK", "FNO"}


def idea_row(idea, status="ACTIVE"):
    return {"idea_id": idea.idea_id, "kind": idea.kind, "symbol": idea.symbol, "side": idea.side, "family": idea.family,
            "status": status, "opened_session": "2026-10-01", "entry": idea.entry, "stop": idea.stop,
            "targets": idea.targets, "contract": idea.contract, "horizon": idea.horizon, "reasons": idea.reasons,
            "entry_at": idea.entry_at.isoformat(), "score": None, "events": []}


def test_top_view_keeps_stocks_and_fno_apart():
    scan = {"as_of": "2026-10-01",
            "buy": [{"symbol": "M", "side": "BUY", "status": "APPROACHING", "score": 80},
                    {"symbol": "Q", "side": "BUY", "status": "APPROACHING", "score": 70}],
            "sell": [{"symbol": "X", "side": "SELL", "status": "APPROACHING", "score": 75}]}
    view = top_view(scan, [idea_row(equity_idea()), idea_row(option_idea())], 6, allow_sell=True)   # T-871: research rows
    assert [(r["symbol"], r["status"]) for r in view["stocks"]["buy"]] == [("M", "TRIGGERED"), ("Q", "APPROACHING")]
    assert [r["symbol"] for r in view["stocks"]["sell"]] == ["X"]  # an option on X does not hide its stock setup
    assert [(r["symbol"], r["segment"]) for r in view["fno"]["puts"]] == [("X", "FNO")] and view["fno"]["calls"] == []
    assert [r["symbol"] for r in view["sell"]] == ["X"] and view["sell"][0]["segment"] == "FNO"  # legacy merged list


def test_stock_exit_cards_name_the_event_time_entry_and_return():
    idea = equity_idea()
    prev = ctx(close=350, ema20=340, ema50=330, ema200=300, atr=10)
    hit = step_equity(idea, bar(3, 350, 358, 349, 357, 1, day=date(2026, 9, 24), span=15), 15, prev, PARAMS)[0]
    text = render(idea, hit)
    assert text.splitlines()[0] == "✅ M hit the target on 24 Sep '26, 10:15 am"
    assert "Recco. price ₹346.85 · Target ₹357.15 · Returns +2.97%" in text and "🕒" not in text
    stopped = equity_idea()
    gone = step_equity(stopped, bar(20, 330, 331, 320, 321, 1, day=date(2026, 9, 24), span=15), 15, prev, PARAMS,
                       can_convert=False)[0]
    lines = render(stopped, gone).splitlines()
    assert lines[0] == "🛑 M hit stop loss on 24 Sep '26, 2:30 pm"
    assert lines[1] == "Recco. price ₹346.85 · Stoploss ₹326.20 · Returns -5.95%"


def test_ideas_and_inbox_endpoints_filter_by_segment(tmp_path: Path, monkeypatch):
    from orchestrator.tests.test_monitor_links import simulated_eligible_evidence
    simulated_eligible_evidence(monkeypatch)
    # T-229: these fixtures are dated in the past; pin the lapse clock inside their session so the queue rules
    # (which would otherwise lapse them) do not change what this test checks.
    from orchestrator.ideas import monitor
    monkeypatch.setattr(monitor, "clock", lambda: datetime(2026, 9, 23, 15, 5, tzinfo=IST))
    settings = make_settings(tmp_path / "orchestrator.sqlite3", insight=False)
    store = IdeaStore(settings.database_path, "LIVE")
    store.initialize()
    store.save_ideas([equity_idea(), option_idea()])
    with TestClient(create_app(settings)) as client:
        stock = client.get("/api/orchestrator/ideas", params={"segment": "stock"}).json()["items"]
        fno = client.get("/api/orchestrator/ideas", params={"segment": "FNO"}).json()["items"]
        assert [(i["symbol"], i["segment"]) for i in stock] == [("M", "STOCK")]
        assert [(i["symbol"], i["segment"]) for i in fno] == [("X", "FNO")]
        assert client.get("/api/orchestrator/ideas", params={"segment": "bonds"}).status_code == 422
        inbox = client.get("/api/orchestrator/inbox", params={"segment": "STOCK"}).json()
        assert {i["category"] for i in inbox["items"]} == {"STOCK_IDEA"}
        assert inbox["pending_by_segment"] == {"STOCK": 1, "FNO": 1}
        top = client.get("/api/orchestrator/ideas/top").json()
        assert top["stocks"] == {"buy": [], "sell": []} and top["fno"] == {"calls": [], "puts": []}


def test_ideas_config_serves_the_risk_limits_from_risk_yaml(tmp_path: Path):
    """Approval cards check 1-lot risk and reward:risk against risk.yaml, not numbers copied into the dashboard."""
    import yaml
    from orchestrator.ideas.risk_gate import RISK_CONFIG
    risk = yaml.safe_load(RISK_CONFIG.read_text(encoding="utf-8"))
    settings = make_settings(tmp_path / "orchestrator.sqlite3", insight=False)
    with TestClient(create_app(settings)) as client:
        limits = client.get("/api/orchestrator/ideas/config").json()["risk_limits"]
    # T-400: no rupee ceiling anywhere; 1R and the daily budget are computed (null without Kite margins), ADVISORY
    assert "trading" not in risk and "max_daily_loss_rupees" not in limits and "daily_budget_rupees" in limits
    assert limits["limits_enforcement"] == "ADVISORY"
    assert limits["min_risk_reward"] == risk["entry"]["min_risk_reward"]

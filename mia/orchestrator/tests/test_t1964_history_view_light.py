"""T-1964 (live 29 Oct 11:10 IST, in session): GET /inbox?view=history (the Desk's Done lane and the Charts Finished lane,
desk-model / query-core, polled every 60 s by every open Desk) took 3.3 s, Server-Timing annotate 3,234 ms, browser p95
3.5 s against 500 ms. Root cause: the read gave every actionable row (pending, and the ~70 held cards inside their
window) the full card annotation (backtest lookup, the shared quote batch, card facts), and then HISTORY_VIEW cut it
away: its readers (desk-rows decidedEntriesToday) drop pending rows and list an in-window held card from /monitor's held
lane. Now every history row gets the light shape; the full card stays on the default list, /monitor and
GET /inbox/{event_id}. Every row and quote is SIMULATED; no Kite, no network, no orders."""
from __future__ import annotations

import json
from pathlib import Path

import replay_lab.backtest.lookup as lookup
from orchestrator.ideas import liquidity
from orchestrator.ideas.router import card_annotation
from orchestrator.tests.test_t566_inbox_diet import INBOX, backtest_block, client, seed  # noqa: F401 (fixture)

# the history body's size per row (mia/config/ui/perf-budget.json, the inbox apiReads entry's maxBytesPerRow)
BUDGET = json.loads((Path(__file__).resolve().parents[2] / "config" / "ui" / "perf-budget.json").read_text("utf-8"))
HISTORY_ROW_MAX_BYTES = next(r["maxBytesPerRow"] for r in BUDGET["apiReads"] if r["route"] == "/api/orchestrator/inbox")
# what desk-rows.js decidedEntriesToday / endedRows and the closed-trade review read from a history row
SCREEN_FIELDS = ("event_id", "status", "category", "event_at", "received_at", "title", "symbol", "segment", "source")


def _counting(monkeypatch):
    calls = {"backtest": 0, "quotes": 0}

    def counted_backtest(*a, **k):
        calls["backtest"] += 1
        return backtest_block(*a, **k)

    async def counted_prefetch(contracts, *_a, **_k):
        calls["quotes"] += len(contracts or [])
        return {}
    monkeypatch.setattr(lookup, "backtest_for", counted_backtest)
    monkeypatch.setattr(liquidity, "prefetch_contract_quotes", counted_prefetch)
    return calls


def test_history_view_never_fully_annotates_and_keeps_the_screen_fields(client, monkeypatch):
    c, store = client
    decided, pending = seed(store, lapsed=40, pending=60, rejected=10)
    calls = _counting(monkeypatch)
    lean = c.get(INBOX, params={"mode": "live", "limit": 200, "view": "history"})
    assert lean.status_code == 200, lean.text
    # old code: one backtest lookup and one quote per pending card (60 each) on every Desk history poll
    assert calls == {"backtest": 0, "quotes": 0}, calls
    body = lean.json()
    rows = {i["event_id"]: i for i in body["items"]}
    assert set(rows) == set(decided) | set(pending) and body["view"] == "history"
    assert len(lean.content) < HISTORY_ROW_MAX_BYTES * len(rows), len(lean.content)
    for row in rows.values():
        for key in SCREEN_FIELDS:
            assert key in row, key
        pay = row["payload"]
        assert pay["idea_id"] and pay["event_type"] and pay["contract"]["tradingsymbol"]
        assert pay["detail"]["stop"] == 8.0 and pay["detail"]["targets"] == [11.0, 12.0, 13.0]
        assert "approval" not in row and "backtest" not in row and "sizing" not in row
        if pay["event_type"] == "IDEA":   # the closed-trade review's rule limits
            assert {ch["name"] for ch in row["risk_gate"]["checks"]} == set(card_annotation.LIGHT_RULE_CHECKS)
    for event_id in decided:
        assert rows[event_id]["decided_at"] and rows[event_id]["decision_note"]
    # the full card is unchanged where a screen reads it: the default list and the case file's detail read
    listed = c.get(INBOX, params={"mode": "live", "limit": 200}).json()
    assert calls["backtest"] >= len(pending) and calls["quotes"] >= len(pending)
    full_rows = {i["event_id"]: i for i in listed["items"]}
    assert all(full_rows[e]["backtest"]["view"] == "summary" for e in pending)
    detail = c.get(f"{INBOX}/{pending[0]}", params={"mode": "live"}).json()["item"]
    assert detail["risk_gate"].get("view") != "light" and len(detail["backtest"]["layers"]) == 3


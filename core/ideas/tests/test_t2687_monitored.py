"""T-2687 (owner 2 Nov 2026): 'Monitor this idea' recorded APPROVED and nothing showed what happened afterwards. The
Monitored read lists every approved idea, newest click first, with which came first of target 1 / stop / time exit /
expiry (the idea's own lifecycle), the live premium in session only, and the paper result since the click (the paper
ledger's rules, entered at the click's quote). Before T-2687 ideas.monitored did not exist, so every test failed.
SIMULATED fixtures, fixed clock; no Kite, no orders."""
from __future__ import annotations

import asyncio

from fastapi import FastAPI
from fastapi.testclient import TestClient

from ideas import monitored
from ideas.ideas import liquidity
from ideas.tests.test_t236_session_outcomes import ACT, CONTRACT, DAY, STOP, T1, at, make, store
from option_charges import load_costs

NOW = at("11:00")
TIME_EXIT = ("TIME_EXIT", "10:50", 5.0, dict(return_pct=-2.0))


def approve(s, idea_id: str, clicked: str, ask: float | None = 5.3) -> None:
    """One APPROVED inbox row for the idea, clicked at ``clicked`` (IST HH:MM), with the click's quote."""
    event_id = f"ev-{idea_id}"
    s.inbox.accept(event_id=event_id, source="IDEAS", category="FNO_IDEA", title=f"X {idea_id}", message="entry",
                   payload={"idea_id": idea_id, "contract": dict(CONTRACT), "entry": 5.1, "stop": 4.2,
                            "targets": [6.0, 6.5]}, symbol="X", event_at=at("10:20").isoformat())
    snapshot = {"schema": 2, "levels": {"entry": 5.1, "stop": 4.2, "targets": [6.0, 6.5]},
                "quote": {"ask": ask, "bid": 5.0, "ltp": 5.2, "as_of": at(clicked).isoformat()} if ask else None}
    s.inbox.decide(event_id, True, "", snapshot)
    with s.inbox.connect() as conn:   # the click time is the fixture's, not the wall clock's
        conn.execute("UPDATE notification_inbox SET decided_at=? WHERE event_id=?", (at(clicked).isoformat(), event_id))


def fixture(tmp_path):
    s = store(tmp_path)
    s.save_ideas([make("WIN", [ACT, T1], "ACTIVE"), make("LOSS", [ACT, STOP], "CLOSED", family="OTHER_FAM"),
                  make("EXP", [ACT, TIME_EXIT], "CLOSED"), make("OPEN", [ACT], "ACTIVE")])
    for idea_id, clicked in (("LOSS", "10:21"), ("WIN", "10:22"), ("EXP", "10:23"), ("OPEN", "10:24")):
        approve(s, idea_id, clicked)
    return s


def test_t2687_every_approved_idea_newest_click_first_with_which_came_first(tmp_path):
    body = monitored.build(fixture(tmp_path), NOW, load_costs())
    rows = {r["idea_id"]: r for r in body["items"]}
    assert [r["idea_id"] for r in body["items"]] == ["OPEN", "EXP", "WIN", "LOSS"]   # newest click first
    assert body["label"] == monitored.LABEL and all(r["label"] == monitored.LABEL for r in body["items"])
    assert rows["WIN"]["outcome"]["first"] == "T1" and rows["WIN"]["outcome"]["first_at"] == at("10:30").isoformat()
    assert rows["LOSS"]["outcome"]["first"] == "STOP" and rows["LOSS"]["outcome"]["exit_type"] == "STOP_HIT"
    assert rows["EXP"]["outcome"]["first"] == "TIME_EXIT" and rows["EXP"]["outcome"]["exit_at"] == at("10:50").isoformat()
    assert rows["OPEN"]["outcome"]["first"] == "OPEN" and rows["OPEN"]["events"] == []
    # the events in the order they happened, each saying whether it came after the click
    assert [(e["type"], e["after_click"]) for e in rows["LOSS"]["events"]] == [("STOP_HIT", True)]
    assert rows["LOSS"]["levels"] == {"entry": 5.1, "t1": 6.0, "t2": 6.5, "stop": 4.2}
    assert rows["LOSS"]["contract"] == CONTRACT["tradingsymbol"]
    # urgency: a target or stop hit today first, then the open ideas
    assert rows["LOSS"]["urgency"] == rows["WIN"]["urgency"] == rows["EXP"]["urgency"] == "act"
    assert rows["OPEN"]["urgency"] == "watch"


def test_t2687_paper_result_since_the_click_uses_the_paper_ledger_rules(tmp_path):
    rows = {r["idea_id"]: r for r in monitored.build(fixture(tmp_path), NOW, load_costs())["items"]}
    loss = rows["LOSS"]["paper"]
    assert loss["entry_fill"] == 5.3 and loss["entry_fill_basis"] == "CLICK_QUOTE"   # the ask the owner saw
    assert loss["exit_fill"] == 4.2 and loss["status"] == "CLOSED"
    assert loss["gross_rupees_1_lot"] == round((4.2 - 5.3) * 100, 2) and loss["costs_rupees_1_lot"] > 0
    assert loss["net_rupees_1_lot"] == round(loss["gross_rupees_1_lot"] - loss["costs_rupees_1_lot"], 2)
    assert rows["OPEN"]["paper"]["status"] == "OPEN" and rows["OPEN"]["paper"]["net_rupees_1_lot"] is None


def test_t2687_without_a_click_quote_the_paper_entry_is_labelled_fallback(tmp_path):
    s = store(tmp_path)
    s.save_ideas([make("LOSS", [ACT, STOP], "CLOSED")])
    approve(s, "LOSS", "10:21", ask=None)
    paper = monitored.build(s, NOW, load_costs())["items"][0]["paper"]
    assert paper["entry_fill"] == 5.1 and paper["entry_fill_basis"] == "FALLBACK"


def test_t2687_rejected_lapsed_and_older_than_the_window_are_not_listed(tmp_path):
    s = fixture(tmp_path)
    s.inbox.accept(event_id="ev-rej", source="IDEAS", category="FNO_IDEA", title="X", message="m",
                   payload={"idea_id": "WIN"}, symbol="X")
    s.inbox.decide("ev-rej", False)
    assert "ev-rej" not in {r["event_id"] for r in monitored.build(s, NOW, None)["items"]}
    later = monitored.build(s, at("11:00").replace(year=2026, month=11, day=20), None, days=30)
    assert later["items"] == []


def test_t2687_live_premium_only_in_session(tmp_path, monkeypatch):
    s = fixture(tmp_path)
    symbol = CONTRACT["tradingsymbol"]
    quote = {"leg": {"bidprice": 5.6, "askPrice": 5.7, "lastPrice": 5.65}, "timestamp": NOW.isoformat(),
             "source": "KITE_LIVE"}
    calls = []

    async def fake(contracts, *a, **k):
        calls.append([c["tradingsymbol"] for c in contracts])
        return {symbol: (quote, None)}
    monkeypatch.setattr(liquidity, "prefetch_contract_quotes", fake)
    monkeypatch.setattr(liquidity, "quiet_since", lambda now: None)            # in session: prices can move
    body = asyncio.run(monitored.read(s, NOW, load_costs()))
    rows = {r["idea_id"]: r for r in body["items"]}
    assert body["in_session"] is True and calls == [[symbol]]                   # one read for the open ideas
    assert rows["OPEN"]["live"]["price"] == 5.6 and rows["OPEN"]["live"]["basis"] == "BEST_BID"
    mark = rows["OPEN"]["paper"]
    assert mark["status"] == "MARK" and mark["exit_fill"] == 5.6 and mark["exit_fill_basis"] == "LIVE_BID"
    assert mark["gross_rupees_1_lot"] == round((5.6 - 5.3) * 100, 2)

    calls.clear()
    monkeypatch.setattr(liquidity, "quiet_since", lambda now: NOW)             # after the close: nothing is read
    body = asyncio.run(monitored.read(s, NOW, load_costs()))
    assert body["in_session"] is False and calls == []
    assert all(r["live"] is None for r in body["items"])
    assert {r["live_reason"] for r in body["items"]} == {"market closed: no live premium"}
    assert next(r for r in body["items"] if r["idea_id"] == "OPEN")["paper"]["status"] == "OPEN"


def test_t2687_route_answers_the_read(tmp_path, monkeypatch):
    s = fixture(tmp_path)
    monkeypatch.setattr(liquidity, "quiet_since", lambda now: NOW)
    monkeypatch.setattr(monitored.clk, "now", lambda *a: NOW)
    app = FastAPI()
    app.include_router(monitored.build_router(s))
    response = TestClient(app).get("/api/ideas/monitored")
    assert response.status_code == 200
    assert [r["idea_id"] for r in response.json()["items"]] == ["OPEN", "EXP", "WIN", "LOSS"]
    assert TestClient(app).get("/api/ideas/monitored?days=0").status_code == 422

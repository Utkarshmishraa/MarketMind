"""9 Oct 2026 live-demo path, end to end over the real routes (temp databases, SIMULATED ideas and positions; no Kite,
no orders, no Telegram).

pending F&O idea -> desk queue -> Approve (POST /inbox/{id}/approve) -> APPROVED with the risk-gate / backtest verdicts
in the same row -> WAITING_ENTRY link -> lifecycle events (ACTIVATED, TARGET_1_HIT, STOP_TRAILED, TRAILING_STOP_HIT / STOP_HIT) reach the
/monitor alerts feed and attach to the row -> the user's own Kite leg auto-links (a user's skip is never overwritten)
-> the leg closes and the link closes. Also: a double click / concurrent approvals leave exactly one terminal state,
an approval after the window is refused with its reason, nothing is forwarded while forwarding is OFF and no request
goes to any order endpoint. The final /monitor body is fed to the real desk model (desk-model.js) under node.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import threading
from dataclasses import replace
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from ideas.api import create_app
from ideas.ideas import monitor
from ideas.ideas.store import IdeaStore
from ideas.tests.test_monitor_links import Tracker, at, make_idea, position, simulated_eligible_evidence, take_ready
from ideas.tests.test_runtime import make_settings

SYMBOL = "X26OCT100CE"
REASON = "SIMULATED demo test: risk checks unavailable offline, levels checked by hand"
DASH = Path(__file__).resolve().parents[2] / "web" / "lib" / "desk-logic"


class Clock:
    def __init__(self, hm: str):
        self.now = at(hm)

    def set(self, hm: str) -> None:
        self.now = at(hm)

    def __call__(self):
        return self.now


@pytest.fixture
def demo(tmp_path, monkeypatch):
    simulated_eligible_evidence(monkeypatch)
    from ideas.tests.test_t1775_essential_unavailable import essentials_verified
    essentials_verified(monkeypatch)   # T-1775: these tests isolate approve-to-track; the essentials are verified
    clock = Clock("10:05")
    monkeypatch.setattr(monitor, "clock", clock)
    tracker = Tracker()
    monkeypatch.setattr(monitor, "tracker_positions", tracker)
    from ideas.tests.test_t1380_monitor_snapshot import every_read_rebuilds
    every_read_rebuilds(monkeypatch)   # each simulated poll is seconds apart in reality (the Tracker stub sends no hint)
    sent: list[str] = []   # every outbound HTTP request the app makes during the flow

    real_async_send, real_send = httpx.AsyncClient.send, httpx.Client.send

    async def async_send(self, request, *args, **kwargs):
        sent.append(str(request.url))
        return await real_async_send(self, request, *args, **kwargs)

    def send(self, request, *args, **kwargs):
        if request.url.host != "testserver":
            sent.append(str(request.url))
        return real_send(self, request, *args, **kwargs)

    monkeypatch.setattr(httpx.AsyncClient, "send", async_send)
    monkeypatch.setattr(httpx.Client, "send", send)
    settings = replace(make_settings(tmp_path / "o.sqlite3", insight=False), trade_tracker_url="http://tracker.test")
    store = IdeaStore(settings.database_path, "LIVE")
    store.initialize()
    with TestClient(create_app(settings)) as c:
        yield c, store, tracker, clock, sent


def _entry_event(created: list[dict], event_type: str = "IDEA") -> str:
    return next(i["event_id"] for i in created if i["payload"]["event_type"] == event_type)


def _approve(c, event_id: str, reason: str = REASON):
    return c.post(f"/api/orchestrator/inbox/{event_id}/approve", json={"override_reason": reason})


def _monitor(c, store):
    """One desk poll as it runs live (T-442): the server-side worker pass does the bookkeeping (lapse sweep, link
    lapses, auto-link, link closing) every early_exit.worker_interval_seconds; the GET itself only reads."""
    import asyncio

    async def no_annotation(items):
        return None
    asyncio.run(monitor.build_monitor(store, "http://tracker.test", (None, None), no_annotation, bookkeeping=True))
    return c.get("/api/orchestrator/monitor")


def _alerts_for(body: dict, symbol: str) -> list[str]:
    return [a["event_type"] for a in body["alerts"] if a.get("tradingsymbol") == symbol]


def test_pending_to_approved_to_tracked_to_closed(demo, monkeypatch):
    take_ready(monkeypatch)   # T-2127: approval mechanics; the take-or-watch rule is tested on its own
    c, store, tracker, clock, sent = demo
    idea = make_idea("demo", SYMBOL, 1)                       # IDEA at 10:00, entry 10, stop 8, T 11/12/13
    event_id = _entry_event(store.save_ideas([idea]))

    # 1. the desk queue shows it as an entry to decide
    body = _monitor(c, store).json()
    queued = body["queue"]["items"] + body["queue"]["blocked"]
    assert [i["event_id"] for i in queued] == [event_id]
    assert queued[0]["status"] == "PENDING_APPROVAL" and queued[0]["risk_gate"]["verdict"] in ("PASS", "BLOCK", "UNAVAILABLE")

    # 2. approve over the real route; the verdicts shown are stored in the approval row itself (T-250 ADR-9)
    approved = _approve(c, event_id)
    assert approved.status_code == 200, approved.text
    row = approved.json()
    assert row["status"] == "APPROVED" and row["decided_at"]
    snap = row["decision_snapshot"]
    assert snap["risk_gate"] is not None and "verdict" in snap["risk_gate"]
    assert snap["backtest"] is not None and "status" in snap["backtest"]
    assert snap["levels"]["idea_id"] == "demo" and snap["levels"]["contract"]["tradingsymbol"] == SYMBOL
    assert [h["to"] for h in row["history"]] == ["APPROVED"]
    link = row["link"]
    assert link["state"] == "WAITING_ENTRY" and link["tradingsymbol"] == SYMBOL and link["idea_id"] == "demo"
    # T-487: the approval record is complete as stored: the quote the gate judged with its age, the config versions,
    # the code commit and the link id (read back, never recomputed)
    assert snap["schema"] == 2 and set(snap["config"]) == {"risk_yaml_version", "backtest_gate_version"}
    assert snap["code"]["commit"] and "describe" in snap["code"]
    assert snap["quote"] is not None and "verdict" in snap["quote"] and "age_seconds_at_approval" in snap["quote"]
    assert snap["link_id"] == link["link_id"]
    # T-501: the risk planned at the decision is stored with it (T-400 should-fix 3)
    assert snap["sizing"] is not None and "planned_risk_per_lot" in snap["sizing"] and "sized_on" in snap["sizing"]
    assert store.inbox.get(event_id)["decision_snapshot"] == snap, "the response shows exactly the stored record"

    # 3. double click: the second approval is refused, the row keeps ONE terminal state, ONE link
    again = _approve(c, event_id)
    assert again.status_code == 409 and "Already APPROVED" in again.json()["detail"]
    assert c.post(f"/api/orchestrator/inbox/{event_id}/reject", json={}).status_code == 409
    assert store.inbox.get(event_id)["status"] == "APPROVED" and len(store.links()) == 1

    body = _monitor(c, store).json()
    assert [w["link_id"] for w in body["waiting"]] == [link["link_id"]]
    assert all(i["event_id"] != event_id for i in body["queue"]["items"] + body["queue"]["blocked"])

    # 4. lifecycle: the idea activates; the user buys the exact contract in Kite; auto-link
    clock.set("10:12")
    idea.emit("ACTIVATED", at("10:10"), 10.0, stop=8.0, targets=[11.0, 12.0, 13.0])
    created = store.save_ideas([idea])
    activated_id = _entry_event(created, "ACTIVATED")
    tracker.items = [position("kite-1", SYMBOL, "10:11", ltp=10.4)]
    body = _monitor(c, store).json()
    mine = body["active"][0]
    assert mine["source"] == "MIA_IDEA" and mine["link"]["basis"] == "AUTO_SYMBOL" and mine["idea"]["idea_id"] == "demo"
    assert body["waiting"] == [] and store.link(link["link_id"])["state"] == "ENTERED"
    # the ACTIVATED entry of an idea already approved: approving it again never creates a second link
    # the staged idea's ACTIVATED is a second entry row of the SAME approved idea: it says so (desk: no Approve,
    # "already approved"), and approving it anyway never creates a second link
    activated_row = next(i for i in body["queue"]["items"] + body["queue"]["blocked"] if i["event_id"] == activated_id)
    # T-1338: + the link basis (AUTO_ALERT = bought without approving, approved_at None)
    assert activated_row["already_approved"] == {"link_id": link["link_id"], "state": "ENTERED",
                                                 "approved_at": link["approved_at"], "inbox_event_id": event_id,
                                                 "basis": "AUTO_SYMBOL"}
    desk_queue = _desk_rows(body, at("10:12"))
    dup = next(r for r in desk_queue["queue"] if r["key"] == f"q:{activated_id}")
    assert dup["approvable"] is False and dup["chip"]["text"] == "APPROVED" and "already approved" in dup["reason"].lower()
    assert _approve(c, activated_id).status_code == 200
    assert len(store.links()) == 1 and store.link(link["link_id"])["state"] == "ENTERED"

    # 5. T1, trail, stop on the approved idea reach the alerts feed, newest first, attached by contract
    clock.set("10:40")
    # the real detail keys of lifecycle.step_option / manage_exits (T1 moves the stop to cost, then the trail)
    idea.emit("TARGET_1_HIT", at("10:30"), 11.0, return_pct=10.0, new_stop=10.0, final=False)
    idea.emit("STOP_TRAILED", at("10:35"), 11.8, new_stop=10.5, previous_stop=10.0, reason="TRAILING", peak=11.9,
              return_pct=18.0, next_target_number=2, next_target=12.0, final_target=13.0, locked_pct=5.0)
    created = store.save_ideas([idea])
    assert {i["payload"]["event_type"] for i in created} == {"TARGET_1_HIT", "STOP_TRAILED"}
    tracker.items = [position("kite-1", SYMBOL, "10:11", ltp=11.2)]
    body = _monitor(c, store).json()
    assert _alerts_for(body, SYMBOL)[:2] == ["STOP_TRAILED", "TARGET_1_HIT"]
    assert body["active"][0]["link"]["link_id"] == link["link_id"]   # still linked after the idea's updates

    clock.set("10:52")
    idea.emit("TRAILING_STOP_HIT", at("10:50"), 10.5, return_pct=5.0, targets_hit=1)   # a stop after T1 is a trailing stop
    idea.status = "CLOSED"
    store.save_ideas([idea])
    tracker.items = [position("kite-1", SYMBOL, "10:11", ltp=10.4)]
    body = _monitor(c, store).json()
    assert _alerts_for(body, SYMBOL)[0] == "TRAILING_STOP_HIT"
    # the idea closing does not unlink or close the user's own open leg (only the Tracker closing it does)
    assert body["active"][0]["link"]["link_id"] == link["link_id"] and store.link(link["link_id"])["state"] == "ENTERED"
    monitor_open = body

    # 6. the user exits in Kite: the leg leaves the live list and the link closes
    clock.set("11:00")
    tracker.items = [position("kite-1", SYMBOL, "10:11", status="CLOSED")]
    body = _monitor(c, store).json()
    assert body["active"] == [] and store.link(link["link_id"])["state"] == "CLOSED"
    assert [h["to"] for h in store.link(link["link_id"])["history"]] == ["WAITING_ENTRY", "ENTERED", "CLOSED"]

    # 7. nothing leaves the app (T-1183: no forwarder): no order endpoint and no outside call was made
    assert "forward_status" not in store.inbox.get(event_id)
    assert not [u for u in sent if "/orders" in u or "place_order" in u], sent

    _desk_model_check(monitor_open, at("10:52"))


def test_user_skip_is_never_overwritten_by_auto_link(demo, monkeypatch):
    take_ready(monkeypatch)   # T-2127: approval mechanics; the take-or-watch rule is tested on its own
    c, store, tracker, clock, _ = demo
    event_id = _entry_event(store.save_ideas([make_idea("skip", SYMBOL, 1)]))
    link = _approve(c, event_id).json()["link"]
    skipped = c.post(f"/api/orchestrator/links/{link['link_id']}/skip", json={"note": "not taking it"})
    assert skipped.status_code == 200 and skipped.json()["state"] == "SKIPPED"
    clock.set("10:20")
    tracker.items = [position("kite-2", SYMBOL, "10:15")]       # the user buys the contract anyway
    body = _monitor(c, store).json()
    assert body["active"][0]["link"] is None and store.link(link["link_id"])["state"] == "SKIPPED"
    assert c.post(f"/api/orchestrator/links/{link['link_id']}/enter", json={"position_id": "kite-2"}).status_code == 409


def test_personal_position_can_adopt_one_exact_pending_idea_after_fresh_gates(demo, monkeypatch):
    c, store, tracker, _, _ = demo
    idea = make_idea("adopt", SYMBOL, 1)
    event_id = _entry_event(store.save_ideas([idea]))
    tracker.items = [position("personal-adopt", SYMBOL, "10:03")]

    from ideas.ideas import liquidity

    async def live_quote(*args, **kwargs):
        return {"verdict": "OK", "source": "LIVE", "as_of": "2026-10-05T04:35:00+00:00",
                "bid": 10.0, "ask": 10.1, "ltp": 10.0, "spread_pct": 1.0, "volume_lots": 20,
                "oi_lots": 500, "lot_size": 100, "reasons": []}

    monkeypatch.setattr(liquidity, "option_quote", live_quote)
    response = c.post("/api/orchestrator/links/adopt?mode=live", json={
        "idea_id": "adopt", "position_id": "personal-adopt", "override_reason": REASON,
    })

    assert response.status_code == 200, response.text
    result = response.json()
    assert result["status"] == "APPROVED" and result["adopted_after_entry"] is True
    assert result["decision_snapshot"]["adopted_after_entry"] is True
    assert result["decision_snapshot"]["approved_alert_quality_eligible"] is False
    assert result["link"]["state"] == "ENTERED" and result["link"]["position_id"] == "personal-adopt"
    assert result["link"]["link_basis"] == "MANUAL"
    assert result["link"]["history"][0]["note"].startswith("adopted after entry")
    assert store.inbox.get(event_id)["status"] == "APPROVED" and len(store.links()) == 1
    active = _monitor(c, store).json()["active"][0]
    assert active["link"]["adopted_after_entry"] is True
    assert active["source_label"] == "MIA idea · adopted after entry"


def test_adoption_refuses_ambiguous_or_nonmatching_personal_positions(demo):
    c, store, tracker, _, _ = demo
    store.save_ideas([make_idea("adopt-a", SYMBOL, 1), make_idea("adopt-b", SYMBOL, 1, "10:01")])
    tracker.items = [position("personal-adopt", SYMBOL, "10:03")]
    ambiguous = c.post("/api/orchestrator/links/adopt", json={"idea_id": "adopt-a", "position_id": "personal-adopt"})
    assert ambiguous.status_code == 409 and "unique" in ambiguous.json()["detail"]

    unmatched = c.post("/api/orchestrator/links/adopt", json={"idea_id": "adopt-a", "position_id": "missing"})
    assert unmatched.status_code == 409 and "not open" in unmatched.json()["detail"]
    assert store.links() == []


def test_adoption_refuses_a_hard_gate_block(demo, monkeypatch):
    c, store, tracker, _, _ = demo
    event_id = _entry_event(store.save_ideas([make_idea("adopt-blocked", SYMBOL, 1)]))
    tracker.items = [position("personal-adopt", SYMBOL, "10:03")]
    from ideas.ideas import liquidity

    async def no_quote(*args, **kwargs):
        return {"verdict": "UNAVAILABLE", "source": None, "as_of": None, "bid": None, "ask": None,
                "ltp": None, "spread_pct": None, "volume_lots": None, "oi_lots": None, "lot_size": 100,
                "reasons": ["simulated missing quote"]}

    monkeypatch.setattr(liquidity, "option_quote", no_quote)
    response = c.post("/api/orchestrator/links/adopt", json={"idea_id": "adopt-blocked", "position_id": "personal-adopt"})
    assert response.status_code == 409 and "Not approvable" in response.json()["detail"]
    assert store.inbox.get(event_id)["status"] == "PENDING_APPROVAL" and store.links() == []


def test_concurrent_approvals_leave_exactly_one_terminal_state(demo):
    _, store, _, _, _ = demo
    event_id = _entry_event(store.save_ideas([make_idea("race", SYMBOL, 1)]))
    results: list[str] = []
    barrier = threading.Barrier(6)

    def worker(approve_it: bool) -> None:
        barrier.wait()
        try:
            results.append(store.inbox.decide(event_id, approve_it, "SIMULATED race")["status"])
        except ValueError as exc:
            results.append(f"refused: {exc}")

    threads = [threading.Thread(target=worker, args=(i % 2 == 0,)) for i in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    winners = [r for r in results if not r.startswith("refused")]
    assert len(winners) == 1, results
    final = store.inbox.get(event_id)
    assert final["status"] == winners[0] and len(final["history"]) == 1


def test_approval_after_the_window_is_refused_with_its_reason(demo):
    c, store, _, clock, _ = demo
    event_id = _entry_event(store.save_ideas([make_idea("late", SYMBOL, 1)]))
    clock.set("15:01")                                          # staged.idea_expiry 15:00: the entry never traded
    refused = _approve(c, event_id)
    assert refused.status_code == 409
    assert refused.json()["detail"].startswith("Lapsed: idea expired")
    assert store.inbox.get(event_id)["status"] == "LAPSED" and store.links() == []
    # a rejected item cannot be approved either
    other = _entry_event(store.save_ideas([make_idea("rej", "Y26OCT100CE", 2, when="15:02")]))
    clock.set("15:03")
    assert c.post(f"/api/orchestrator/inbox/{other}/reject", json={}).status_code == 200
    assert "Already REJECTED" in _approve(c, other).json()["detail"]


def test_idea_closing_before_the_monitor_read_still_links_the_users_earlier_buy(demo, monkeypatch):
    """The user buys the approved contract; the idea stops out before the next /monitor read (3 s Tracker poll + 15 s
    desk poll, and the 60 s background sweep never sees positions). The buy happened while the link was waiting, so it
    is the approved trade: it must link, not show as a personal leg 'matches MIA idea (not approved)'."""
    take_ready(monkeypatch)   # T-2127: approval mechanics; the take-or-watch rule is tested on its own
    c, store, tracker, clock, _ = demo
    idea = make_idea("fast", SYMBOL, 1)
    event_id = _entry_event(store.save_ideas([idea]))
    link = _approve(c, event_id).json()["link"]
    idea.emit("ACTIVATED", at("10:06"), 10.0, stop=8.0, targets=[11.0, 12.0, 13.0])
    idea.emit("STOP_HIT", at("10:08"), 8.0, return_pct=-20.0, targets_hit=0)
    idea.status = "CLOSED"
    store.save_ideas([idea])
    clock.set("10:09")
    monitor.lapse_waiting(store, clock(), monitor.load_monitoring())   # the background sweep runs first
    assert store.link(link["link_id"])["state"] == "LAPSED"
    tracker.items = [position("kite-3", SYMBOL, "10:07", ltp=7.9)]     # bought at 10:07, before the stop
    body = _monitor(c, store).json()
    row = body["active"][0]
    assert row["link"] is not None and row["link"]["link_id"] == link["link_id"], row
    assert row["source"] == "MIA_IDEA" and row["hint"] is None
    assert store.link(link["link_id"])["state"] == "ENTERED"


def test_a_buy_after_the_link_lapsed_is_personal_and_says_the_idea_was_approved(demo, monkeypatch):
    take_ready(monkeypatch)   # T-2127: approval mechanics; the take-or-watch rule is tested on its own
    c, store, tracker, clock, _ = demo
    idea = make_idea("gone", SYMBOL, 1)
    link = _approve(c, _entry_event(store.save_ideas([idea]))).json()["link"]
    idea.emit("ACTIVATED", at("10:06"), 10.0, stop=8.0, targets=[11.0, 12.0, 13.0])
    idea.emit("STOP_HIT", at("10:08"), 8.0, return_pct=-20.0, targets_hit=0)
    idea.status = "CLOSED"
    store.save_ideas([idea])
    clock.set("10:09")
    monitor.lapse_waiting(store, clock(), monitor.load_monitoring())
    tracker.items = [position("kite-4", SYMBOL, "10:20")]              # bought AFTER the idea had stopped out
    clock.set("10:21")
    row = _monitor(c, store).json()["active"][0]
    assert row["link"] is None and store.link(link["link_id"])["state"] == "LAPSED"
    assert "not approved" not in json.dumps(row["hint"])
    assert row["hint"]["idea_ids"] == ["gone"] and "approved" in row["hint"]["note"]


_QUEUE_SCRIPT = """
const path = require('node:path');
const F = require(path.join(process.argv[1], 'desk-format.js'));
const M = require(path.join(process.argv[1], 'desk-model.js'));
let raw = ''; process.stdin.on('data', d => raw += d); process.stdin.on('end', () => {
  const {monitor, now} = JSON.parse(raw);
  const desk = M.buildDesk({monitor, ideas: [], history: []}, {now});
  // T-1580: the entry cards are listed under Ready to take, Take with care (a written reason) or Watch only (not approvable)
  const queue = desk.lanes.filter(l => ['decide', 'care', 'watch'].includes(l.id)).flatMap(l => l.rows).filter(r => r.lane === 'approve').map(r => ({key: r.key, approvable: r.approvable, chip: r.chip,
    reason: r.approval.reason}));
  process.stdout.write(JSON.stringify({queue}));
});"""


def _desk_rows(body: dict, now) -> dict:
    node = shutil.which("node")
    if node is None:
        pytest.skip("node not installed")
    done = subprocess.run([node, "-e", _QUEUE_SCRIPT, str(DASH)], input=json.dumps({"monitor": body, "now": now.timestamp() * 1000}),
                          capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def _desk_model_check(body: dict, now) -> None:
    """The real /monitor body through the real row models: the linked trade is a My trades row of the shared row model
    (desk-rows.js: the Charts rail and an alert's trade; T-2507 took the lane off the Desk) tagged with its idea, the
    idea's T1 / trail / stop updates are on that row with their times, and nothing in the Desk's queue is approvable."""
    node = shutil.which("node")
    if node is None:
        pytest.skip("node not installed")
    script = """
const path = require('node:path');
const R = require(path.join(process.argv[1], 'desk-rows.js'));
const M = require(path.join(process.argv[1], 'desk-model.js'));
let raw = ''; process.stdin.on('data', d => raw += d); process.stdin.on('end', () => {
  const {monitor, now} = JSON.parse(raw);
  const src = {monitor, ideas: [], history: []};
  const desk = M.buildDesk(src, {now});
  if (desk.lanes.some(l => l.id === 'active')) throw new Error('the Desk shows no My trades lane (T-2507)');
  const mine = R.buildDesk(src, {now}).lanes.find(l => l.id === 'active').rows;   // open positions (T-612)
  const out = mine.map(r => ({key: r.key, ideaId: r.ideaId, kind: r.kind, sub: r.sub, chip: r.chip,
    alerts: r.alerts.map(g => ({type: g.latest.event_type, at: g.latest.event_at, tier: g.tier}))}));
  const ideas = desk.lanes.find(l => l.id === 'decide').rows;   // T-1401: Decide now holds the approvable and the tracked-waiting rows
  const approve = ideas.filter(r => r.lane === 'approve' && r.approvable).map(r => r.key);
  process.stdout.write(JSON.stringify({mine: out, approve, waiting: ideas.filter(r => r.lane === 'waiting').length}));
});"""
    done = subprocess.run([node, "-e", script, str(DASH)], input=json.dumps({"monitor": body, "now": now.timestamp() * 1000}),
                          capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    desk = json.loads(done.stdout)
    assert len(desk["mine"]) == 1 and desk["waiting"] == 0
    row = desk["mine"][0]
    assert row["ideaId"] == "demo" and row["kind"] == "position"
    types = [a["type"] for a in row["alerts"]]
    assert {"TRAILING_STOP_HIT", "STOP_TRAILED", "TARGET_1_HIT"} <= set(types), row
    assert all(a["at"] for a in row["alerts"])                    # every update carries its own time
    assert desk["approve"] == []

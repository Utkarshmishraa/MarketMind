"""T-229: idea <-> position links, auto-link (D2), the /monitor read model and its stability (no Kite, no orders).

The Tracker is replaced by a stub of /api/trades/personal/positions; every position is SIMULATED."""
from __future__ import annotations

import asyncio
from dataclasses import replace
from datetime import date, datetime, time

import pytest
from fastapi.testclient import TestClient

from ideas import clock as clk
from ideas.api import create_app
from ideas.ideas import monitor
from ideas.ideas.lifecycle import Idea
from ideas.ideas.series import IST
from ideas.ideas.store import IdeaStore
from ideas.tests.test_runtime import make_settings

DAY = date(2026, 10, 5)
CFG = monitor.load_monitoring()


def at(hm: str, day: date = DAY) -> datetime:
    return datetime.combine(day, time.fromisoformat(hm), IST)


def contract(symbol: str, token: int) -> dict:
    return {"tradingsymbol": symbol, "instrument_token": token, "expiry": "2026-10-27", "exchange": "NFO",
            "label": symbol, "display_name": symbol, "expiry_display": "27 Oct 2026", "strike_display": "100",
            "option_type": "CE", "lot_size": 100, "strike": 100.0, "underlying": "X"}


def make_idea(idea_id: str, symbol: str, token: int, when: str = "10:00", status: str = "ACTIVE") -> Idea:
    idea = Idea(idea_id=idea_id, kind="OPTION", symbol="X", side="BUY", family="STAGED_BREAKOUT", horizon="OPTION",
                entry=10.0, entry_at=at(when), stop=8.0, targets=[11.0, 12.0, 13.0], reasons=["SIMULATED"],
                opened_session=DAY, contract=contract(symbol, token), status=status)
    idea.emit("IDEA", at(when), 10.0, horizon="OPTION", stop=8.0, targets=[11.0, 12.0, 13.0], reasons=["SIMULATED"],
              underlying_invalidation=None, score=None, condition="above", cycle=1)
    return idea


def position(pid: str, symbol: str, opened: str | None, ltp: float = 11.0, status: str = "OPEN",
             first_seen: str | None = None, day: date = DAY) -> dict:
    return {"id": pid, "source": "PERSONAL", "tradingsymbol": symbol, "display_name": f"{symbol} (SIMULATED)",
            "exchange": "NFO", "instrument_token": 1, "kind": "OPTION", "underlying": "X", "expiry": "2026-10-27",
            "side": "BUY", "quantity": 100, "lots": 1, "lot_size": 100, "avg_price": 10.0, "ltp": ltp,
            "pnl": (ltp - 10.0) * 100, "pnl_pct": round((ltp - 10.0) * 10, 2),
            "opened_at": at(opened, day).isoformat() if opened else None,
            "opened_at_basis": "FIRST_SEEN_BY_TRACKER" if opened else "CARRIED_FROM_EARLIER_SESSION",
            "first_seen": at(first_seen or opened or "09:15", day).isoformat(), "status": status,
            "closed_at": at("12:00").isoformat() if status == "CLOSED" else None,
            "exit_price": 12.0 if status == "CLOSED" else None,
            "levels": {"status": "AVAILABLE", "stop": 8.0, "targets": [11.5, 12.5], "trailing_stop": None,
                       "current_stop": 8.0},
            "risk": {}, "events": [{"type": "PERSONAL_OPENED", "at": at(opened or "09:15").isoformat()}],
            "verdict": {"action": "HOLD", "headline": "Hold — stop 8.00", "stop": 8.0}}


class Tracker:
    def __init__(self):
        self.items: list[dict] | None = []
        self.sync = at("10:00")

    async def __call__(self, url, timeout):
        if self.items is None:
            return None, "Trade Tracker unreachable (ConnectError)"
        closed = [p for p in self.items if p.get("status") == "CLOSED"]
        # T-253: the Tracker's single day summary (the monitor passes it through; it computes no P&L itself)
        day = {"trades": len(closed), "realised": 200.0 * len(closed), "unrealised": 0.0, "total": 200.0 * len(closed)}
        return {"items": [dict(p) for p in self.items], "day": day,
                "sync": {"last_sync_at": self.sync.isoformat()}}, None


@pytest.fixture
def env(tmp_path, monkeypatch):
    simulated_eligible_evidence(monkeypatch)
    store = IdeaStore(tmp_path / "o.sqlite3", "LIVE")
    store.initialize()
    tracker = Tracker()
    monkeypatch.setattr(monitor, "tracker_positions", tracker)
    return store, tracker


async def _no_gate(items):
    return None


def simulated_eligible_evidence(monkeypatch):
    """Monitor mechanics need eligible inputs; this is NOT strategy certification.

    Keep production enforcement enabled, and replace only its evidence provider
    in tests that exercise approvals/links rather than quantitative validation.
    """
    from ideas.ideas import backtest_gate
    from backtest.core.gate_store import gate_config_version

    def verdicts(store, items, **kwargs):
        return {event.event_id: {
            'verdict': 'ELIGIBLE', 'code': 'SIMULATED_ELIGIBLE_INPUT',
            'reason': 'Synthetic eligible evidence for lifecycle mechanics only',
            'mode': 'enforce', 'source': 'SIMULATED_TEST_FIXTURE',
            'config_version': gate_config_version(),
        } for idea, event in items if event.type in {'IDEA', 'ACTIVATED', 'NEW_IDEA', 'WATCHLIST'}}

    monkeypatch.setattr(backtest_gate, 'verdicts_for', verdicts)


def take_ready(monkeypatch):
    """T-2127: the approve route takes TAKE cards only (desk_action.py). Tests of what happens AFTER an approval (links,
    entry, skip, lapse) judge a fresh pending entry card TAKE so their SIMULATED cards need no live quote; an update of
    an idea already approved keeps its real verdict. The take-or-watch rule itself is tested in
    test_t2127_approve_take_only.py."""
    from ideas.ideas import desk_action
    real = desk_action.verdict

    def verdict(item, lane, advisory=None):   # T-2261: the advisory switch, passed through
        if lane == "items" and item.get("status") == "PENDING_APPROVAL" and not item.get("already_approved"):
            return {"desk_action": desk_action.TAKE, "why_take": "SIMULATED: approval mechanics only"}
        return real(item, lane, advisory)
    monkeypatch.setattr(desk_action, "verdict", verdict)


def build(store, now: str):
    # T-442: the bookkeeping (sweep, link lapses, auto-link, link closing) is the server-side worker pass; a GET never
    # writes. These tests drive that pass (bookkeeping=True) and read the body it builds.
    return asyncio.run(monitor.build_monitor(store, "http://tracker.test", (None, None), _no_gate, now=at(now),
                                             bookkeeping=True))


def approve(store, idea: Idea, when: str) -> dict:
    # This shared mechanics helper always declares its synthetic evidence, even
    # for callers whose fixture does not install the provider stub above.
    from ideas.ideas.backtest_gate import Screen
    from backtest.core.gate_store import gate_config_version
    verdicts = {e.event_id: {'verdict': 'ELIGIBLE', 'config_version': gate_config_version(),
                            'source': 'SIMULATED_TEST_FIXTURE', 'code': 'SIMULATED_ELIGIBLE_INPUT'}
                for e in idea.events if e.type in {'IDEA', 'ACTIVATED', 'NEW_IDEA', 'WATCHLIST'}}
    created = store.save_ideas([idea], screen=Screen(True, verdicts))
    event_id = [c for c in created if c["payload"]["event_type"] == "IDEA"][0]["event_id"]
    item = store.inbox.decide(event_id, True, "SIMULATED approval")
    return stored_waiting_link(store, item, at(when))


def stored_waiting_link(store, item: dict, now: datetime) -> dict:
    """T-2784: a WAITING_ENTRY link as an approval stored it before the approve route and its link writer were
    retired (lapsing at the session close). Live links of that age, and an unlinked manual link, still wait."""
    session = now.astimezone(IST).date()
    close = datetime.combine(session, monitor.close_on(CFG, session), IST)
    idea_id = item["payload"]["idea_id"]
    idea = store.ideas_by_id([idea_id]).get(idea_id)
    return store.create_link(item, idea, monitor._iso(now), monitor._iso(close), session.isoformat())


def test_auto_link_on_a_unique_exact_symbol_match(env):
    store, tracker = env
    link = approve(store, make_idea("a", "X26OCT100CE", 1), "10:05")
    assert link["state"] == "WAITING_ENTRY" and link["tradingsymbol"] == "X26OCT100CE"
    assert link["lapse_at"].startswith("2026-10-05T10:10:00")   # T-873: FO.close 15:40 IST (CAS era), stored in UTC
    tracker.items = [position("p1", "X26OCT100CE", "10:20")]
    body = build(store, "10:21")
    row = body["active"][0]
    assert row["source"] == "MIA_IDEA" and row["link"]["basis"] == "AUTO_SYMBOL" and row["idea"]["idea_id"] == "a"
    assert row["source_label"] == "Idea · linked auto" and body["waiting"] == []
    assert store.link(link["link_id"])["state"] == "ENTERED"


def test_two_candidate_ideas_link_nothing(env):
    """The HYUNDAI case: two approved ideas on the same contract; the user chooses."""
    store, tracker = env
    first = approve(store, make_idea("h1", "HYUNDAI26OCT1980PE", 2), "10:05")
    second = approve(store, make_idea("h2", "HYUNDAI26OCT1980PE", 2, "10:30"), "10:31")
    tracker.items = [position("p1", "HYUNDAI26OCT1980PE", "10:40")]
    body = build(store, "10:41")
    row = body["active"][0]
    assert row["link"] is None and row["link_candidates"] == sorted([first["link_id"], second["link_id"]])
    assert {w["link_id"] for w in body["waiting"]} == {first["link_id"], second["link_id"]}


def test_no_link_outside_the_window_or_session(env):
    store, tracker = env
    approve(store, make_idea("a", "X26OCT100CE", 1), "11:00")
    tracker.items = [position("early", "X26OCT100CE", "10:20"),            # 40 min before approval (window 30)
                     position("other-day", "X26OCT100CE", "11:10", day=date(2026, 10, 6))]
    body = build(store, "11:05")
    assert all(r["link"] is None for r in body["active"]) and len(body["waiting"]) == 1
    tracker.items = [position("inside", "X26OCT100CE", "10:31")]           # 29 min before approval
    assert build(store, "11:06")["active"][0]["link"]["basis"] == "AUTO_SYMBOL"


def test_unapproved_match_is_only_a_hint(env):
    store, tracker = env
    store.save_ideas([make_idea("u", "X26OCT100CE", 1)])
    tracker.items = [position("p1", "X26OCT100CE", "10:20")]
    row = build(store, "10:21")["active"][0]
    assert row["link"] is None and row["hint"] == {"idea_ids": ["u"], "note": "matches an idea (not approved)"}
    assert store.links() == []


def test_trade_r_now_is_the_trackers_risk_now_passed_through(env):
    """Rehearsal 9 Oct: one trade R for an open leg (the Tracker's risk_now.r_multiple_now); missing stays None."""
    store, tracker = env
    leg = position("p1", "X26OCT100CE", "10:20", ltp=9.0)
    leg["risk_now"] = {"r_multiple_now": -0.15, "r_multiple_basis": "the trade's own risk from the stop recorded at entry"}
    tracker.items = [leg, position("p2", "X26OCT200CE", "10:25")]
    rows = {r["key"]: r for r in build(store, "10:30")["active"]}
    assert rows["p1"]["r_multiple_now"] == -0.15 and "stop recorded at entry" in rows["p1"]["r_multiple_basis"]
    assert rows["p2"]["r_multiple_now"] is None


def test_t1311_sl_is_mias_stop_and_your_gtt_stop_is_only_reference(env):
    """T-1311 (live 22 Oct KALYANKJIL26OCT530PE: MIA stop 4.05 / T1 8.70, owner's GTT stop 5.00 / target 11.00). The
    monitor's current_stop was the Tracker's risk stop (the farther of MIA / own / GTT stop), so a GTT stop farther
    from price became the Desk's SL and the stop-approaching check. SL is MIA's; the GTT stays in level_sources."""
    store, tracker = env
    leg = position("p1", "X26OCT100CE", "10:20", ltp=9.0)
    leg["risk_now"] = {"stop": 7.5, "stop_source": "BROKER_GTT"}          # your GTT stop is farther than MIA's 8.0
    leg["level_sources"] = {"mia": {"source": "MIA_RULE", "stop": 8.0, "targets": [11.5, 12.5]},
                            "yours": {"source": "BROKER_GTT", "gtt_stop": 7.6, "gtt_target": 14.0}}
    tracker.items = [leg]
    row = build(store, "10:30")["active"][0]
    assert row["current_stop"] == 8.0 and row["current_stop_source"] == "MIA_RULE" and row["targets"] == [11.5, 12.5]
    assert (row["risk_stop"], row["risk_stop_source"]) == (7.5, "BROKER_GTT")
    assert row["level_sources"]["yours"]["gtt_target"] == 14.0 and row["level_sources"]["mia"]["stop"] == 8.0


def test_alert_projection_preserves_idea_id_for_linked_position_effects():
    alert = monitor._alert({"event_id": "stop-1", "category": "OPTION_IDEA", "status": "ALERT_ONLY",
                            "payload": {"event_type": "STOP_HIT", "idea_id": "idea-1"}})
    assert alert["idea_id"] == "idea-1"


def test_closing_the_position_closes_the_link_and_the_row_leaves(env):
    store, tracker = env
    link = approve(store, make_idea("a", "X26OCT100CE", 1), "10:05")
    tracker.items = [position("p1", "X26OCT100CE", "10:20")]
    build(store, "10:21")
    tracker.items = [position("p1", "X26OCT100CE", "10:20", status="CLOSED")]
    body = build(store, "12:01")
    assert body["active"] == [] and store.link(link["link_id"])["state"] == "CLOSED"   # D3: linger 0
    assert body["closed_today"]["count"] == 1 and body["closed_today"]["gross_pnl"] == 200.0


def test_tracker_down_gives_null_active_and_closes_nothing(env):
    store, tracker = env
    link = approve(store, make_idea("a", "X26OCT100CE", 1), "10:05")
    tracker.items = [position("p1", "X26OCT100CE", "10:20")]
    build(store, "10:21")
    tracker.items = None
    body = build(store, "10:30")
    assert body["active"] is None and "unreachable" in body["active_reason"] and body["counts"]["active"] is None
    assert store.link(link["link_id"])["state"] == "ENTERED"


def test_order_is_fixed_by_entry_time_and_version_tracks_only_real_changes(env):
    store, tracker = env
    tracker.items = [position("p2", "B26OCT100CE", "10:30"), position("p1", "A26OCT100CE", "10:10"),
                     position("p0", "C26OCT100CE", None, first_seen="09:15")]
    first = build(store, "10:40")
    assert [r["position_id"] for r in first["active"]] == ["p2", "p1", "p0"]   # newest entry first, carried last
    tracker.items = list(reversed(tracker.items))      # the Tracker's own order (updated_at) changes
    second = build(store, "10:41")                     # as_of and quote age change; nothing drawn changes
    assert [r["position_id"] for r in second["active"]] == ["p2", "p1", "p0"]
    assert second["version"] == first["version"] and second["as_of"] != first["as_of"]
    tracker.items[0] = {**tracker.items[0], "ltp": 12.0}
    third = build(store, "10:42")
    assert third["version"] != second["version"] and [r["position_id"] for r in third["active"]] == ["p2", "p1", "p0"]


def test_waiting_link_lapses_at_session_close_or_when_the_idea_is_invalidated(env):
    store, tracker = env
    link = approve(store, make_idea("a", "X26OCT100CE", 1), "10:05")
    build(store, "15:39")   # T-873: the F&O segment closes 15:40 in the CAS era (was a 15:30 literal)
    assert store.link(link["link_id"])["state"] == "WAITING_ENTRY"
    build(store, "15:40")
    assert store.link(link["link_id"])["state"] == "LAPSED"
    other = approve(store, make_idea("b", "Y26OCT100CE", 3), "10:05")
    with store.connect() as conn:   # the idea closes (stop hit) before the user enters
        conn.execute("UPDATE ideas SET payload_json=json_set(payload_json, '$.status', 'CLOSED') WHERE idea_id='b'")
    monitor.lapse_waiting(store, at("10:10"), CFG)
    assert store.link(other["link_id"])["state_reason"].startswith("lapsed: idea no longer valid")


# ── HTTP: approve creates the link; enter / skip / unlink; guard ──

@pytest.fixture
def client(tmp_path, monkeypatch):
    simulated_eligible_evidence(monkeypatch)
    from ideas.tests.test_t1775_essential_unavailable import essentials_verified
    essentials_verified(monkeypatch)   # T-1775: these tests isolate linking; the essential checks are verified
    monkeypatch.setattr(monitor, "clock", lambda: at("10:05"))
    settings = replace(make_settings(tmp_path / "o.sqlite3", insight=False), trade_tracker_url="http://tracker.test")
    store = IdeaStore(settings.database_path, "LIVE")
    store.initialize()
    tracker = Tracker()
    monkeypatch.setattr(monitor, "tracker_positions", tracker)
    with TestClient(create_app(settings)) as c:
        yield c, store, tracker


def test_enter_unlink_skip_over_http(client):
    c, store, tracker = client
    link = approve(store, make_idea("a", "X26OCT100CE", 1), "10:05")   # a stored approval's waiting link
    assert link["state"] == "WAITING_ENTRY"
    tracker.items = [position("mine", "Z26OCT100CE", "10:04"), position("gone", "X26OCT100CE", "10:04",
                                                                         status="CLOSED")]
    assert c.post(f"/api/ideas/links/{link['link_id']}/enter", json={"position_id": "gone"}).status_code == 409
    entered = c.post(f"/api/ideas/links/{link['link_id']}/enter", json={"position_id": "mine"}).json()
    assert entered["state"] == "ENTERED" and entered["link_basis"] == "MANUAL" and entered["position_id"] == "mine"
    unlinked = c.post(f"/api/ideas/links/{link['link_id']}/unlink", json={"note": "wrong trade"}).json()
    assert unlinked["state"] == "WAITING_ENTRY" and unlinked["position_id"] is None
    assert unlinked["unlinked_positions"] == ["mine"]
    # an unlinked position is never auto-linked back, even on the exact contract
    tracker.items = [position("mine", "X26OCT100CE", "10:04")]
    body = c.get("/api/ideas/monitor").json()
    assert body["active"][0]["link"] is None and store.link(link["link_id"])["state"] == "WAITING_ENTRY"
    assert body["waiting"][0]["candidates"]["same_contract"] == ["mine"]
    skipped = c.post(f"/api/ideas/links/{link['link_id']}/skip", json={"note": "not taking it"}).json()
    assert skipped["state"] == "SKIPPED" and [h["to"] for h in skipped["history"]] == [
        "WAITING_ENTRY", "ENTERED", "WAITING_ENTRY", "SKIPPED"]
    assert c.post(f"/api/ideas/links/{link['link_id']}/skip", json={}).status_code == 409
    assert c.post("/api/ideas/links/nope/skip", json={}).status_code == 404
    assert c.post(f"/api/ideas/links/{link['link_id']}/skip?mode=replay", json={}).status_code == 409
    assert c.get("/api/ideas/monitor", params={"mode": "replay"}).status_code == 422


def test_link_posts_are_same_origin_guarded_and_enter_fails_closed(client):
    c, store, tracker = client
    link = approve(store, make_idea("a", "X26OCT100CE", 1), "10:05")
    evil = {"Origin": "https://evil.example"}
    for action, body in (("enter", {"position_id": "p"}), ("skip", {}), ("unlink", {})):
        assert c.post(f"/api/ideas/links/{link['link_id']}/{action}", json=body, headers=evil).status_code == 403
    tracker.items = None   # Tracker down: never link a position we cannot see
    assert c.post(f"/api/ideas/links/{link['link_id']}/enter", json={"position_id": "p"}).status_code == 503


def test_monitor_body_shape(client):
    c, store, tracker = client
    store.inbox.accept(event_id="p-alert", source="TRACKER", category="PERSONAL_TRADE", title="STOP_NEAR · X",
                       message="SIMULATED", payload={"event_type": "STOP_NEAR", "position_id": "p1"},
                       event_at=at("10:01").isoformat(), status="ALERT_ONLY")
    store.save_ideas([make_idea("a", "X26OCT100CE", 1)])
    tracker.items = [position("p1", "X26OCT100CE", "10:02")]
    body = c.get("/api/ideas/monitor").json()
    assert set(body) >= {"as_of", "version", "active", "waiting", "queue", "alerts", "closed_today", "catalogue",
                         "counts", "config"}
    assert body["catalogue"]["status"] == "UNAVAILABLE" and body["active"][0]["contract_state"] == "UNVERIFIED"
    rows = [a["event_id"] for a in body["alerts"]]   # T-3092: the idea's own entry alert is listed beside the trade's
    assert "p-alert" in rows and len(rows) == 2
    assert [i["payload"]["idea_id"] for i in body["queue"]["items"] + body["queue"]["blocked"]] == ["a"]
    assert body["queue"]["items"] + body["queue"]["blocked"] and \
        (body["queue"]["items"] + body["queue"]["blocked"])[0]["contract_state"] == "UNVERIFIED"
    assert body["config"]["closed_linger_seconds"] == 0 and body["config"]["poll_seconds"] == 15
    assert body["active"][0]["verdict"]["action"] == "HOLD"


def test_ideas_endpoint_reports_contract_state_and_approval(client):
    """T-2108: the endpoint judges expiry on the engine clock, pinned here to the fixture day (5 Oct 2026), so the
    27 Oct contract (X26OCT100CE) stays live whatever the wall clock says; the 29 Sep one is EXPIRED."""
    with clk.use(clk.ManualClock(at("10:30"))):
        _ideas_endpoint_reports_contract_state_and_approval(client)


def _ideas_endpoint_reports_contract_state_and_approval(client):
    c, store, tracker = client
    past = date(2026, 9, 21)
    old = make_idea("old", "X26SEP100CE", 9)
    old.opened_session, old.contract = past, {**old.contract, "expiry": "2026-09-29"}   # valid on its own session
    store.save_ideas([old])
    approve(store, make_idea("a", "X26OCT100CE", 1), "10:05")
    items = {i["idea_id"]: i for i in c.get("/api/ideas/list").json()["items"]}
    assert items["old"]["status"] == "EXPIRED" and items["old"]["stored_status"] == "ACTIVE"   # display only
    assert items["old"]["contract_state"] == "EXPIRED"
    assert items["a"]["contract_state"] == "UNVERIFIED" and items["a"]["status"] == "ACTIVE"   # no list: not "valid"
    assert items["a"]["approval"]["approved"] is True and items["a"]["approval"]["link_state"] == "WAITING_ENTRY"
    with store.connect() as conn:   # the stored status is never rewritten
        assert conn.execute("SELECT status FROM ideas WHERE idea_id='old'").fetchone()[0] == "ACTIVE"

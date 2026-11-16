"""T-1338 (live 22 Oct 13:35-13:43): HDFCBANK26NOV690PE, TMPV26NOV270PE and RADICO26NOV4200PE were bought on the exact
contracts of alerted LIVE ideas (750ba83d, 098a1bf6, 81141d5b) minutes after the alerts; no link was recorded, so the
Desk and the review could not compare the fill with core's plan and the Tracker planned each fill again.

Root cause: the only automatic link (monitor.auto_link, AUTO_SYMBOL) matches a position to a WAITING_ENTRY link, and a
WAITING_ENTRY link exists only after the card is approved in Ideas (create_link_on_approval). None of the three
cards was approved, so there was nothing to match; the exact-contract match existed only as a read-only hint
("matches core idea (not approved)") and as personal_match's derived SESSION_MATCH, never as a link.

Fix: the worker pass links an OPEN BUY on the exact tradingsymbol (and exchange) of an idea whose entry card core put up
today, bought at or after that card, as an ENTERED link with basis AUTO_ALERT (no approval time, labelled "linked
automatically (alerted, not approved)"); the Tracker's levels then are that idea's plan, labelled as such. Never a
different strike or expiry; two alerted ideas on one contract stay unlinked with the reason. Every idea and position
here is SIMULATED; no Kite, no network, no orders."""
from __future__ import annotations

import asyncio
import sqlite3
from dataclasses import replace
from datetime import timezone

import pytest
from fastapi.testclient import TestClient

from ideas.api import create_app
from ideas.ideas import levels, monitor
from ideas.ideas.store import IdeaStore
from ideas.tests.test_monitor_links import (Tracker, at, build, make_idea, position,
                                                   simulated_eligible_evidence)
from ideas.tests.test_runtime import make_settings

SYMBOL = "X26OCT100CE"


@pytest.fixture
def env(tmp_path, monkeypatch):
    simulated_eligible_evidence(monkeypatch)
    store = IdeaStore(tmp_path / "o.sqlite3", "LIVE")
    store.initialize()
    tracker = Tracker()
    monkeypatch.setattr(monitor, "tracker_positions", tracker)
    return store, tracker


def alert(store, idea_id: str, symbol: str, token: int, hm: str) -> dict:
    """Save an idea and put its entry card up at ``hm`` IST (received_at: when core put the card up)."""
    created = store.save_ideas([make_idea(idea_id, symbol, token, hm)])
    card = next(c for c in created if c["payload"]["event_type"] == "IDEA")
    with store.inbox.connect() as conn:
        conn.execute("UPDATE notification_inbox SET received_at=? WHERE event_id=?",
                     (at(hm).astimezone(timezone.utc).isoformat(), card["event_id"]))
    return card


def test_a_buy_on_the_exact_contract_after_the_alert_links_automatically(env):
    store, tracker = env
    card = alert(store, "750ba83d", SYMBOL, 1, "13:30")
    tracker.items = [position("p1", SYMBOL, "13:35")]
    body = build(store, "13:36")
    links = store.links()
    assert len(links) == 1, "old code: an unapproved card had no WAITING_ENTRY link, so nothing ever linked"
    link = links[0]
    assert link["state"] == "ENTERED" and link["link_basis"] == "AUTO_ALERT" and link["position_id"] == "p1"
    assert link["approved_at"] is None, "an automatic link is never an approval"
    assert link["inbox_event_id"] == card["event_id"] and link["idea_id"] == "750ba83d"
    assert "linked automatically" in link["state_reason"] and "did not approve" in link["state_reason"]
    assert link["history"][0]["by"] == "auto-link (alert match)"
    row = body["active"][0]
    assert row["source_label"] == "Idea · linked automatically (alerted, not approved)"
    assert row["link"]["basis"] == "AUTO_ALERT" and row["idea"]["idea_id"] == "750ba83d" and row["hint"] is None
    assert row["execution_comparison"] is not None   # the Desk compares the fill with the idea's plan
    # T-1186: the trade's deterministic evidence state against the linked idea (not classified by the user: INFERRED)
    assert (row["evidence"]["version"], row["evidence"]["association"], row["evidence"]["idea_id"]) == \
        ("trade-evidence/1", "INFERRED", "750ba83d")
    assert row["evidence"]["state"] != "NO_ALERT"
    build(store, "13:37")
    assert len(store.links()) == 1   # written once


def test_never_a_different_strike_expiry_or_a_buy_before_the_alert(env):
    store, tracker = env
    alert(store, "a", SYMBOL, 1, "13:30")
    tracker.items = [position("strike", "X26OCT110CE", "13:35"), position("expiry", "X26NOV100CE", "13:35"),
                     position("early", SYMBOL, "13:29")]
    body = build(store, "13:36")
    assert store.links() == [] and all(r["link"] is None for r in body["active"])


def test_two_alerted_ideas_on_one_contract_stay_unlinked_with_the_reason(env):
    store, tracker = env
    alert(store, "i1", SYMBOL, 1, "13:00")
    alert(store, "i2", SYMBOL, 1, "13:20")
    tracker.items = [position("p1", SYMBOL, "13:35")]
    row = build(store, "13:36")["active"][0]
    assert store.links() == [] and row["link"] is None
    assert row["hint"]["idea_ids"] == ["i1", "i2"]
    assert row["hint"]["note"].startswith("not linked: 2 alerted ideas on this exact contract today")


def test_a_get_shows_the_match_and_writes_nothing(env):
    store, tracker = env
    alert(store, "a", SYMBOL, 1, "13:30")
    tracker.items = [position("p1", SYMBOL, "13:35")]
    body = asyncio.run(monitor.build_monitor(store, "http://tracker.test", (None, None), _no_gate, now=at("13:36")))
    assert store.links() == []   # T-442: a GET never writes
    assert body["active"][0]["hint"]["note"].startswith("matches the idea alerted on this exact contract")


async def _no_gate(items):
    return None


def test_an_approved_idea_keeps_its_own_link_flow(env):
    """A card the user approved links by AUTO_SYMBOL exactly as before; the alert match never adds a second link."""
    from ideas.tests.test_monitor_links import approve
    store, tracker = env
    link = approve(store, make_idea("a", SYMBOL, 1, "13:30"), "13:31")
    tracker.items = [position("p1", SYMBOL, "13:35")]
    build(store, "13:36")
    assert [(ln["link_id"], ln["link_basis"], ln["state"]) for ln in store.links()] == [
        (link["link_id"], "AUTO_SYMBOL", "ENTERED")]


def test_levels_of_an_automatic_link_are_the_ideas_plan_labelled_not_approved(monkeypatch):
    class Store:
        def links(self, states=None, session=None, idea_ids=None):
            return [{"link_id": "lk", "idea_id": "750ba83d", "state": "ENTERED", "position_id": "p1",
                     "link_basis": "AUTO_ALERT"}]

        def idea(self, idea_id, events="full"):
            return {"idea_id": idea_id, "stop": 13.40, "targets": [16.5, 18.5]}

    async def gather(service, req, now=None):
        return None, None, None, ["fixture: no daily context"]
    monkeypatch.setattr(levels, "gather", gather)

    class Service:
        store = Store()
    req = {"kind": "OPTION", "tradingsymbol": "HDFCBANK26NOV690PE", "underlying": "HDFCBANK", "side": "BUY",
           "entry_price": 15.6, "quantity": 550, "lot_size": 550, "opened_at": "2026-10-22T08:05:00+00:00",
           "expiry": "2026-11-25", "strike": 690, "option_type": "PE", "position_id": "p1"}
    out = asyncio.run(levels.levels_for(Service(), req))
    assert out["basis"] == "ALERTED_IDEA_PLAN" and out["stop"] == 13.40 and out["idea_id"] == "750ba83d"
    assert "linked automatically" in out["method"] and "you approved" not in out["method"]


def test_unlinking_an_automatic_link_skips_it_and_it_never_relinks(tmp_path, monkeypatch):
    simulated_eligible_evidence(monkeypatch)
    monkeypatch.setattr(monitor, "clock", lambda: at("13:40"))
    settings = replace(make_settings(tmp_path / "o.sqlite3", insight=False), trade_tracker_url="http://tracker.test")
    store = IdeaStore(settings.database_path, "LIVE")
    store.initialize()
    tracker = Tracker()
    monkeypatch.setattr(monitor, "tracker_positions", tracker)
    alert(store, "a", SYMBOL, 1, "13:30")
    tracker.items = [position("p1", SYMBOL, "13:35")]
    build(store, "13:36")
    link = store.links()[0]
    with TestClient(create_app(settings)) as c:
        out = c.post(f"/api/ideas/links/{link['link_id']}/unlink", json={"note": "not that idea"}).json()
    assert out["state"] == "SKIPPED" and out["position_id"] is None, "never an approved idea waiting for entry"
    build(store, "13:41")
    assert [ln["state"] for ln in store.links()] == ["SKIPPED"]


def test_migration_keeps_every_link_and_allows_the_automatic_basis(tmp_path):
    from shared.observability.sqlite_migrations import migrate
    from ideas.ideas.persistence_migrations import _MIGRATIONS
    path = tmp_path / "old.sqlite3"
    migrate(path, _MIGRATIONS[:3])
    old_schema = """CREATE TABLE idea_position_links (
      link_id TEXT PRIMARY KEY, idea_id TEXT NOT NULL, inbox_event_id TEXT NOT NULL UNIQUE, category TEXT NOT NULL,
      segment TEXT NOT NULL, tradingsymbol TEXT, exchange TEXT, instrument_token INTEGER, underlying TEXT,
      session TEXT NOT NULL,
      state TEXT NOT NULL CHECK (state IN ('WAITING_ENTRY','ENTERED','SKIPPED','LAPSED','CLOSED')),
      state_reason TEXT, link_basis TEXT CHECK (link_basis IN ('AUTO_SYMBOL','MANUAL') OR link_basis IS NULL),
      position_id TEXT UNIQUE,
      approved_at TEXT NOT NULL, lapse_at TEXT, entered_at TEXT, closed_at TEXT, updated_at TEXT NOT NULL,
      history_json TEXT NOT NULL DEFAULT '[]')"""
    with sqlite3.connect(path) as conn:
        conn.execute(old_schema)
        conn.execute("INSERT INTO idea_position_links (link_id, idea_id, inbox_event_id, category, segment, session,"
                     " state, link_basis, position_id, approved_at, updated_at) VALUES"
                     " ('l1','i1','e1','OPTION_IDEA','FNO','2026-10-21','ENTERED','AUTO_SYMBOL','p0','t','t')")
        with pytest.raises(sqlite3.IntegrityError):   # the old table refuses the automatic basis
            conn.execute("INSERT INTO idea_position_links (link_id, idea_id, inbox_event_id, category, segment,"
                         " session, state, link_basis, approved_at, updated_at) VALUES"
                         " ('l2','i2','e2','OPTION_IDEA','FNO','2026-10-22','ENTERED','AUTO_ALERT',NULL,'t')")
    assert migrate(path, _MIGRATIONS).applied == [4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15]   # T-3651: 15 alert fact log; T-3611: 14 alert news context; T-3554: 13 lifecycle episodes; T-3549: 12 alert lifecycle; T-3503: 11 alert_events client_ref; T-3266: 10 options lane log; T-1579: 5 = card verdicts; T-1038: 6 = close kind; T-2591: 7; T-2040: 8
    with sqlite3.connect(path) as conn:
        assert conn.execute("SELECT link_id, link_basis, position_id, approved_at FROM idea_position_links").fetchall() \
            == [("l1", "AUTO_SYMBOL", "p0", "t")]
        conn.execute("INSERT INTO idea_position_links (link_id, idea_id, inbox_event_id, category, segment, session,"
                     " state, link_basis, approved_at, updated_at) VALUES"
                     " ('l2','i2','e2','OPTION_IDEA','FNO','2026-10-22','ENTERED','AUTO_ALERT',NULL,'t')")
        names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='index'")}
        assert {"links_state", "links_idea"} <= names


def test_the_trackers_plan_check_is_cheap_when_the_position_is_not_linked(monkeypatch):
    gathered = []

    async def gather(service, req, now=None):
        gathered.append(req)
        return None, None, None, []
    monkeypatch.setattr(levels, "gather", gather)

    class Store:
        def links(self, states=None, session=None, idea_ids=None):
            return []

    class Service:
        store = Store()
    out = asyncio.run(levels.levels_for(Service(), {"kind": "OPTION", "position_id": "p1", "plan_check": True}))
    assert out["status"] == "NO_PLAN" and gathered == [], "no rule levels are recomputed for a plan check"

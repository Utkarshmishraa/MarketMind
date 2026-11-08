"""T-1315 (T-1304 live 22 Oct 2026, finding C; finding B's duplicate rule is deleted, T-3110). Every idea, contract and price
here is SIMULATED; no Kite, no network, no orders.

C: entry alerts of withdrawn / cancelled / stopped ideas stayed FIRING until 15:40 (31 open, 17 COFORGE): a closing
   event of an idea resolves its open entry alerts.
Each test fails on the code before T-1315."""
from __future__ import annotations

from datetime import timedelta

import pytest

from ideas import aiad_validation
from ideas.alerts import config as service_config
from ideas.alerts import service
from ideas.alerts.model import Fact
from ideas.ideas.backtest_gate import Screen, hold_record
from ideas.ideas.store import IdeaStore
from ideas.tests.test_monitor_links import at, make_idea
from ideas.tests.test_t911_alert_service import CFG, T0


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(aiad_validation, "submit_idea", lambda *a, **k: None)
    s = IdeaStore(tmp_path / "o.sqlite3", "LIVE")
    s.initialize()
    return s


def _eligible(*ideas, held: tuple[str, ...] = ()) -> Screen:
    verdicts = {e.event_id: {"verdict": "ELIGIBLE", "source": "SIMULATED_TEST_FIXTURE", "code": "SIMULATED_ELIGIBLE_INPUT"}
                for i in ideas for e in i.events if e.type in {"IDEA", "ACTIVATED", "NEW_IDEA", "WATCHLIST"}}
    holds = {e.event_id: hold_record(e.event_id, {"code": "SIMULATED_HOLD", "reason": "SIMULATED"})
             for i in ideas if i.idea_id in held for e in i.events}
    return Screen(True, verdicts, holds, set(held))


def _pass(store, *ideas, held: tuple[str, ...] = ()):
    """One live pass the way ideas/service.py saves it: for today's session, seen on the bar of its newest event."""
    seen = max(e.at for i in ideas for e in i.events)
    return store.save_ideas(list(ideas), screen=_eligible(*ideas, held=held), detected_at=seen,
                            live_session=ideas[0].opened_session)


def _inbox_types(store, idea_id: str) -> list[str]:
    rows = store.inbox.select(statuses=["PENDING_APPROVAL", "ALERT_ONLY", "HELD_BACKTEST"], limit=500)
    return sorted(r["payload"]["event_type"] for r in rows if r["payload"].get("idea_id") == idea_id)


def _staged_and_intraday(token: int = 9500):
    staged = make_idea("s-bharti", "BHARTISIM26NOV1920CE", token, "11:15")      # family STAGED_BREAKOUT
    intraday = make_idea("i-bharti", "BHARTISIM26NOV1920CE", token, "11:15")    # the same bar time: a tie
    intraday.family, intraday.horizon = "INTRADAY_BREAKOUT", "INTRADAY"
    intraday.events.clear()
    intraday.emit("NEW_IDEA", at("11:15"), 10.0, horizon="INTRADAY", stop=8.0, targets=[11.0, 12.0, 13.0],
                  reasons=["SIMULATED"], underlying_invalidation=1000.0, score=None)
    return staged, intraday


# ── C: closing events resolve the idea's open entry alerts ─────────────────────────────────────────────────────────

def _entry(idea_id="I-SIM-1", ref="en1", kind="IDEA"):
    return Fact(kind=kind, subject=f"idea:{idea_id}", severity="action", producer="TEST", producer_ref=ref, at=T0,
                entry=True, idea_id=idea_id, category="OPTION_IDEA")


def _closing(kind, ref, subject="idea:I-SIM-1", idea_id="I-SIM-1", severity="info", at=T0 + timedelta(minutes=5)):
    return Fact(kind=kind, subject=subject, severity=severity, producer="TEST", producer_ref=ref, at=at, idea_id=idea_id,
                category="OPTION_IDEA")


@pytest.mark.parametrize("kind", ["IDEA_WITHDRAWN", "IDEA_CANCELLED", "SIGNAL_INVALIDATED", "IDEA_EXPIRED", "STOP_HIT",
                                  "TRAILING_STOP_HIT", "TARGET_1_HIT", "TIME_EXIT", "EXPIRY_EXIT"])
def test_a_closing_event_resolves_the_ideas_open_entry_alert(store, kind):
    with store.connect() as conn:
        entry = service.report_in(conn, _entry(), T0, cfg=CFG)
        service.report_in(conn, _closing(kind, "c1"), T0 + timedelta(minutes=5), cfg=CFG)
        row = service.get(conn, entry["alert_id"])
    assert row["state"] == "RESOLVED" and row["resolve_reason"] == "SUPERSEDED"   # old: FIRING until its TTL


def test_a_linked_trades_stop_resolves_the_ideas_entry_alert_and_nothing_else(store):
    with store.connect() as conn:
        mine = service.report_in(conn, _entry(), T0, cfg=CFG)
        other = service.report_in(conn, _entry("I-SIM-2", "en2"), T0, cfg=CFG)
        service.report_in(conn, _closing("STOP_HIT", "c2", subject="pos:P-SIM-1", severity="critical"),
                          T0 + timedelta(minutes=5), cfg=CFG)
        assert service.get(conn, mine["alert_id"])["state"] == "RESOLVED"
        assert service.get(conn, other["alert_id"])["state"] == "FIRING"


def test_a_closing_fact_in_its_own_cooldown_still_resolves_the_entry(store):
    with store.connect() as conn:
        service.report_in(conn, _closing("IDEA_CANCELLED", "c3", at=T0), T0, cfg=CFG)      # an earlier cycle's notice
        service._resolve(conn, _closing("IDEA_CANCELLED", "x", at=T0).alert_id, T0, "TEST", "test")
        entry = service.report_in(conn, _entry(ref="en3"), T0 + timedelta(seconds=10), cfg=CFG)
        out = service.report_in(conn, _closing("IDEA_CANCELLED", "c4", at=T0 + timedelta(seconds=20)),
                                T0 + timedelta(seconds=20), cfg=CFG)
        assert out["decision"] == "SUPPRESSED"
        assert service.get(conn, entry["alert_id"])["state"] == "RESOLVED"


def test_committed_alerts_yaml_names_the_entry_closers_and_the_code_default_matches():
    cfg = service_config.load()
    assert cfg["error"] is None
    named = {k for k, v in cfg["supersedes"].items() if set(service.ENTRY_KINDS) <= set(v)}
    assert named == set(service.ENTRY_CLOSED_BY)          # the file and the code default name the same closers
    committed = service.entry_closers(cfg)
    assert set(committed) == set(service.ENTRY_CLOSED_BY)
    assert all(set(v) == set(service.ENTRY_KINDS) for v in committed.values())
    assert set(service.entry_closers(CFG)) == set(service.ENTRY_CLOSED_BY)   # a file without the rows: code default


def test_withdrawing_a_stored_idea_resolves_its_entry_alert_end_to_end(store):
    idea = make_idea("w-1", "XSIM26OCT100CE", 9508, "10:00")
    store.save_ideas([idea], screen=_eligible(idea))
    with store.connect() as conn:
        before = [dict(r) for r in conn.execute("SELECT state FROM alerts WHERE idea_id='w-1' AND entry=1")]
    assert [r["state"] for r in before] == ["FIRING"]
    with store.connect() as conn:   # the one withdrawal path (the direction arbiter's withdraw_older uses it)
        assert store._withdraw(conn, "w-1", "SIMULATED older side withdrawn", at("10:20"))
    with store.connect() as conn:
        after = [dict(r) for r in conn.execute("SELECT state, resolve_reason FROM alerts WHERE idea_id='w-1' AND entry=1")]
    assert after == [{"state": "RESOLVED", "resolve_reason": "SUPERSEDED"}]

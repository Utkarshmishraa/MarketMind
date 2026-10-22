"""T-1315 (T-1304 live 22 Oct 2026, findings B and C). Every idea, contract and price here is SIMULATED; no Kite, no
network, no orders.

B: BHARTIARTL26NOV1920CE: the staged idea alerted 11:18, an intraday idea for the same contract alerted again 11:27
   (both entries on one bar time), then the staged idea's STOP_HIT 11:46 was silenced with no record (VBL TARGET_1_HIT
   11:02 the same). The idea that alerted first owns the contract and keeps it; its later events are never silenced
   as duplicates; a silenced follow-up is logged with its rule.
C: entry alerts of withdrawn / cancelled / stopped ideas stayed FIRING until 15:40 (31 open, 17 COFORGE): a closing
   event of an idea resolves its open entry alerts.
Each test fails on the code before T-1315."""
from __future__ import annotations

import logging
from datetime import timedelta

import pytest

from orchestrator import aiad_validation
from orchestrator.alerts import config as service_config
from orchestrator.alerts import service
from orchestrator.alerts.model import Fact
from orchestrator.ideas.backtest_gate import Screen, hold_record
from orchestrator.ideas.policy import silence_duplicate_options
from orchestrator.ideas.store import ATTACHED_REASON, IdeaStore
from orchestrator.tests.test_monitor_links import at, make_idea
from orchestrator.tests.test_t911_alert_service import CFG, T0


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
    """One live pass the way ideas/service.py runs it: duplicate silencing over the whole list (slow before staged),
    then save. Fresh silence marks each pass, as the engine re-derives the ideas."""
    for idea in ideas:
        idea.silent_events.clear()
        idea.silent_reasons.clear()
    silence_duplicate_options(list(ideas), set(held) or None)
    return store.save_ideas(list(ideas), screen=_eligible(*ideas, held=held))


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


# ── B: the idea that alerted first owns the contract ───────────────────────────────────────────────────────────────

def test_the_idea_that_alerted_first_keeps_the_contract_on_a_bar_time_tie(store):
    staged, intraday = _staged_and_intraday()
    _pass(store, staged)                                             # 11:18: only the staged idea exists; it alerts
    assert _inbox_types(store, "s-bharti") == ["IDEA"]
    _pass(store, intraday, staged)                                   # 11:27: the intraday idea appears on the same bar
    assert _inbox_types(store, "i-bharti") == []                     # old: its NEW_IDEA alerted the contract again
    with store.connect() as conn:
        row = conn.execute("SELECT shown, reason FROM idea_notify_log WHERE idea_id='i-bharti'").fetchone()
    assert (row["shown"], row["reason"]) == (0, ATTACHED_REASON)   # T-1352: recorded on the owner, never created
    staged.status = "CLOSED"
    staged.emit("STOP_HIT", at("11:46"), 8.0, return_pct=-20.0, targets_hit=0)
    _pass(store, intraday, staged)
    assert _inbox_types(store, "s-bharti") == ["IDEA", "STOP_HIT"]   # old: silenced as duplicate_option, no inbox row


def test_a_target_of_the_alerted_idea_is_never_silenced_and_the_duplicates_follow_ups_are(store, caplog):
    staged, intraday = _staged_and_intraday(9501)
    _pass(store, staged)
    _pass(store, intraday, staged)
    staged.emit("TARGET_1_HIT", at("12:02"), 11.0, return_pct=10.0, new_stop=10.0, final=False)
    intraday.emit("TARGET_1_HIT", at("12:02"), 11.0, return_pct=10.0, new_stop=10.0, final=False)
    with caplog.at_level(logging.INFO, logger="orchestrator.ideas.store"):
        _pass(store, intraday, staged)
    assert _inbox_types(store, "s-bharti") == ["IDEA", "TARGET_1_HIT"]   # old (VBL 11:02): silenced, no record
    assert _inbox_types(store, "i-bharti") == []        # never told about the intraday idea: never its target either
    # T-1352: the intraday idea is never created; its target is recorded on the idea that holds the contract
    assert store.idea("i-bharti") is None
    assert store.idea("s-bharti")["attached"][0]["last_type"] == "TARGET_1_HIT"


def test_a_silenced_follow_up_is_logged_with_its_rule(store, caplog):
    """The duplicate is saved before its owner in one pass (the owner's entry is earlier on the bars but later in the
    list), so it is created silenced as duplicate_option (T-1352 attaches only to an owner already shown); its
    follow-up is logged with that rule."""
    first, second = make_idea("d-1", "XSIM26OCT100CE", 9502, "10:00"), make_idea("d-2", "XSIM26OCT101CE", 9503, "10:30")
    second.family = "INTRADAY_BREAKOUT"
    second.emit("STOP_HIT", at("10:50"), 8.0, return_pct=-20.0, targets_hit=0)
    with caplog.at_level(logging.INFO, logger="orchestrator.ideas.store"):
        _pass(store, second, first)
    assert _inbox_types(store, "d-2") == []
    lines = [r.getMessage() for r in caplog.records if "idea_followup_silenced" in r.getMessage()]
    assert len(lines) == 1 and "d-2" in lines[0] and "STOP_HIT" in lines[0] and "reason=duplicate_option" in lines[0]


def test_a_genuinely_earlier_owner_still_silences_a_later_entry(store):
    first, second = make_idea("e-1", "XSIM26OCT100CE", 9504, "10:00"), make_idea("e-2", "XSIM26OCT101CE", 9505, "10:30")
    second.family = "INTRADAY_BREAKOUT"
    _pass(store, first, second)
    assert _inbox_types(store, "e-1") == ["IDEA"] and _inbox_types(store, "e-2") == []


def test_a_held_entry_never_owns_the_contract_against_an_eligible_one(store):
    staged, intraday = _staged_and_intraday(9506)
    _pass(store, staged, held=("s-bharti",))                         # routed as HELD_BACKTEST
    _pass(store, intraday, staged, held=("s-bharti",))
    assert _inbox_types(store, "i-bharti") == ["NEW_IDEA"]


def test_the_same_family_on_a_held_contract_is_attached_too(store):
    """T-1352 (RADICO 4200 PE x4): one live idea per contract whatever the lane; the alert rule alone let a same-family
    idea through (it judged families), so the staged lane posted one contract four times."""
    staged, other = _staged_and_intraday(9507)
    other.family = staged.family
    _pass(store, staged)
    _pass(store, other, staged)
    assert _inbox_types(store, "i-bharti") == [] and store.idea("i-bharti") is None


def test_a_caller_that_never_de_duplicates_is_unchanged(store):
    staged, intraday = _staged_and_intraday(9509)
    store.save_ideas([staged], screen=_eligible(staged))           # the replay builders save without the policy
    store.save_ideas([intraday, staged], screen=_eligible(intraday, staged))
    assert _inbox_types(store, "i-bharti") == ["NEW_IDEA"]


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
    store.withdraw_ideas(["w-1"], "SIMULATED trigger gone", at("10:20"))
    with store.connect() as conn:
        after = [dict(r) for r in conn.execute("SELECT state, resolve_reason FROM alerts WHERE idea_id='w-1' AND entry=1")]
    assert after == [{"state": "RESOLVED", "resolve_reason": "SUPERSEDED"}]

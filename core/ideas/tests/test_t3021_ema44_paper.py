"""T-3021 (owner 6 Nov 2026; T-2953 verified only alert; no shadow mode): a 44 EMA signal is a real, stored PAPER idea, so
the paper ledger and the proof rule can read it; it is visible, raises no alert and has no inbox card.

Old code: gateway.mode observe recorded the signal in engine_signals only: no idea, so no paper record, and no walk would
have ended one (only STAGED / INTRADAY / TRIAL families were followed). Mocked catalogue and premium, fixed clock; nothing
reaches Kite and nothing places orders."""
from __future__ import annotations

from datetime import timedelta

from ideas.ideas import own_levels, paper_trials, policy
from ideas.ideas.params import load_params
from ideas.ideas.series import Bar
from ideas.ideas.service import TRIAL_FAMILIES, idea_from_stored
from ideas.signal_router import FAMILY
from ideas.tests.test_signal_router import Harness, cfg_file, no_gate_block, payload  # noqa: F401 - fixtures


def test_the_family_is_paper_only_with_its_ticket():
    assert paper_trials.is_trial(FAMILY) and FAMILY in TRIAL_FAMILIES
    assert FAMILY not in paper_trials.FAMILIES   # no pre-registered Trial row: the service's trial loop never runs it
    assert paper_trials.silent_reason(FAMILY) == {"reason": paper_trials.SILENT_REASON, "cap": None, "ticket": "T-3021"}


def test_an_observed_signal_is_a_silent_paper_idea_with_no_inbox_card(tmp_path, cfg_file, no_gate_block):
    h = Harness(tmp_path, cfg_file("observe"))
    body = h.post(payload()).json()
    assert body["status"] == "observed" and body["idea_id"]
    assert h.inbox() == []
    stored = h.live.ideas(limit=10)
    assert len(stored) == 1 and stored[0]["idea_id"] == body["idea_id"]
    idea = stored[0]
    assert idea["family"] == FAMILY and idea["kind"] == "OPTION" and idea["side"] == "BUY" and idea["notify"] is False
    assert idea["silent_reasons"]["*"]["reason"] == paper_trials.SILENT_REASON
    assert idea["reasons"][0].startswith("PAPER:")
    row = h.call("GET", "/api/ideas/signals").json()["signals"][0]
    assert row["status"] == "observed" and row["idea_id"] == body["idea_id"]    # the observed board keeps it
    assert h.post(payload()).json()["status"] == "duplicate" and len(h.live.ideas(limit=10)) == 1


def test_a_blocked_or_a_research_signal_stores_no_idea(tmp_path, cfg_file, no_gate_block):
    h = Harness(tmp_path, cfg_file("observe"), contracts={"NIFTY": []})
    body = h.post(payload()).json()
    assert body["status"] == "observed" and body["idea_id"] is None and body["would_be"]["status"] == "blocked"
    assert h.live.ideas(limit=10) == []
    h2 = Harness(tmp_path / "research", cfg_file("observe"))
    assert h2.post(payload(family="S01_ORB")).json()["idea_id"] is None and h2.live.ideas(limit=10) == []


def test_a_refused_submit_also_stays_a_silent_paper_idea(tmp_path, cfg_file, no_gate_block):
    h = Harness(tmp_path, cfg_file("submit"), submit_allowed=lambda family: (False, "not certified"))
    body = h.post(payload()).json()
    assert body["status"] == "observed" and body["reason"].startswith("SUBMIT_REFUSED") and body["idea_id"]
    assert h.inbox() == []


def test_the_entry_quote_is_read_so_the_ledger_can_count_the_idea_as_live_evidence(tmp_path, cfg_file, no_gate_block):
    h = Harness(tmp_path, cfg_file("observe"))
    assert h.post(payload()).json()["idea_id"]
    assert h.entry_quotes == [h.live.ideas(limit=10)[0]["contract"]["tradingsymbol"]]


def test_a_blocked_signal_reads_no_entry_quote(tmp_path, cfg_file, no_gate_block):
    h = Harness(tmp_path, cfg_file("observe"), contracts={"NIFTY": []})
    h.post(payload())
    assert h.entry_quotes == []


def test_a_failed_entry_quote_keeps_the_idea_and_the_signal(tmp_path, cfg_file, no_gate_block, caplog):
    h = Harness(tmp_path, cfg_file("observe"))
    h.quote_error = OSError("no quote")
    body = h.post(payload()).json()
    assert body["status"] == "observed" and body["idea_id"] and len(h.live.ideas(limit=10)) == 1
    assert any("signal_paper_idea_failed" in r.getMessage() for r in caplog.records)


def test_a_failed_paper_save_still_records_the_signal(tmp_path, cfg_file, no_gate_block, monkeypatch, caplog):
    h = Harness(tmp_path, cfg_file("observe"))

    def broken(*a, **k):
        raise OSError("disk")
    monkeypatch.setattr(h.live, "save_ideas", broken)
    body = h.post(payload()).json()
    assert body["status"] == "observed" and body["idea_id"] is None
    assert h.call("GET", "/api/ideas/signals").json()["counts"]["observed"] == 1
    assert any("signal_paper_idea_failed" in r.getMessage() for r in caplog.records)


def test_the_notification_budget_keeps_it_silent_and_takes_no_slot(tmp_path, cfg_file, no_gate_block):
    h = Harness(tmp_path, cfg_file("observe"))
    h.post(payload())
    idea = idea_from_stored(h.live.ideas(limit=10, events="full")[0])
    idea.notify = True
    params = load_params()
    policy.apply_notification_budget([idea], params)
    assert idea.notify is False and idea.silent_reasons["*"]["ticket"] == "T-3021"


def test_the_open_paper_idea_is_walked_to_its_exit_on_its_own_levels(tmp_path, cfg_file, no_gate_block):
    h = Harness(tmp_path, cfg_file("observe"))
    h.post(payload())
    rows = h.live.own_levels_open()
    assert [r["family"] for r in rows] == [FAMILY]
    idea = idea_from_stored(rows[0])
    after = idea.events[-1].at
    start = after.replace(second=0, microsecond=0)
    fall = Bar(start, idea.stop + 1, idea.stop + 2, idea.stop - 2, idea.stop - 1, 100)
    events = own_levels.advance(idea, [fall], 5, start + timedelta(minutes=10), load_params(), (), None)
    assert idea.status == "CLOSED" and [e.type for e in events] == ["STOP_HIT"]
    h.live.save_ideas([idea], None, None, start + timedelta(minutes=10), own_levels=frozenset({idea.idea_id}))
    assert h.live.own_levels_open() == []
    assert h.inbox() == []   # the stop raises nothing either


def test_a_replay_store_never_reads_a_paper_idea_as_open(tmp_path):
    from ideas.ideas.store import IdeaStore
    store = IdeaStore(tmp_path / "r.sqlite3", "REPLAY")
    store.initialize()
    assert store.own_levels_open() == []

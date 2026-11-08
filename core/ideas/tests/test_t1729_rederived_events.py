"""T-1729: a lifecycle event that a NEW rule / code version derives for a bar before that version went live is marked
as re-derived. From T-1725 (live 23 Oct 2026): the early-end rules reached the live engine ~13:30 and the first working
pass at 14:07 stored the lapses of the 10:08 / 10:17 notices with bar times hours earlier; nothing in the record said a
mid-session deploy had re-dated them, so a review or study read them as decisions taken at 10:xx.
Every idea, version and commit here is SIMULATED; no Kite, no network, no orders. The first test fails on the old code."""
from __future__ import annotations

import sqlite3

import pytest

from ideas import aiad_validation, rule_version
from ideas.ideas import params as ideas_params
from ideas.ideas.backtest_gate import Screen
from ideas.ideas.store import IdeaStore
from shared.observability import provenance
from ideas.tests.test_monitor_links import at, make_idea


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(aiad_validation, "submit_idea", lambda *a, **k: None)
    real = ideas_params.load_params()
    monkeypatch.setattr(ideas_params, "load_params", lambda path=None: {**real, "direction_arbiter": {"rule": "off"}})
    s = IdeaStore(tmp_path / "o.sqlite3", "LIVE")
    s.initialize()
    return s


def _save(store, *ideas, when: str):
    verdict = {"verdict": "ELIGIBLE", "source": "SIMULATED_TEST_FIXTURE", "code": "SIMULATED_ELIGIBLE_INPUT"}
    screen = Screen(True, {e.event_id: dict(verdict) for i in ideas for e in i.events}, {}, set())
    return store.save_ideas(list(ideas), screen=screen, detected_at=at(when))


def _pe_notice(status: str = "APPROACHING"):
    """A SIMULATED index-option notice (an APPROACHING heads-up, family STAGED_BREAKDOWN)."""
    idea = make_idea("sim-pe", "SIMX26NOV1220PE", 9802, "10:10", status=status)
    idea.family = "STAGED_BREAKDOWN"
    idea.contract = {**idea.contract, "option_type": "PE", "label": "SIMX 1220 PE"}
    idea.events.clear()
    idea.emit("APPROACHING", at("10:10"), 1225.0, level=1222.0, spot=1225.0, distance_atr=0.2, volume_ratio=2.0)
    return idea

EXPIRED_REASON = "Expired: price moved away from the level"


@pytest.fixture
def version(monkeypatch):
    """The (rule_version, code_commit) the next save runs with."""
    state = {"rule": "staged-v1@SIMULATED0001", "commit": "sim-commit-1"}
    monkeypatch.setattr(rule_version, "versions", lambda *a, **k: {"STAGED_BREAKDOWN": state["rule"]})
    monkeypatch.setattr(provenance, "code_commit", lambda: state["commit"])
    return state


def _events(store, idea_id: str) -> list[dict]:
    return store.idea(idea_id)["events"]


def test_a_lapse_derived_by_a_version_deployed_after_its_bar_is_marked_rederived(store, version):
    """The notice is stored at 10:11 by v1; the rules change mid-session and the first v2 pass (14:07) derives a lapse
    at the 10:40 bar. Old code: stored like a live decision at 10:40, nothing marked."""
    pe = _pe_notice()
    _save(store, pe, when="10:11")
    version.update(rule="staged-v2@SIMULATED0002", commit="sim-commit-2")
    pe.status = "EXPIRED"
    pe.emit("IDEA_EXPIRED", at("10:40"), None, reason=EXPIRED_REASON)
    _save(store, pe, when="14:07")
    assert store.last_save.get("rederived") == 1
    notice, lapse = _events(store, "sim-pe")
    assert "rederived" not in notice
    assert lapse["rederived"] == {
        "rule_version": "staged-v2@SIMULATED0002", "code_commit": "sim-commit-2",
        "version_live_since": at("14:07").isoformat(),
        "stored_by": [{"rule_version": "staged-v1@SIMULATED0001", "code_commit": "sim-commit-1"}]}
    assert lapse["at"] == at("10:40").isoformat() and lapse["detected_at"] == at("14:07").isoformat()


def test_a_code_only_deploy_counts_as_a_new_version(store, version):
    pe = _pe_notice()
    _save(store, pe, when="10:11")
    version["commit"] = "sim-commit-hotfix"          # same rules, new code (the 14:07 fast-pass fix)
    pe.status = "EXPIRED"
    pe.emit("IDEA_EXPIRED", at("10:40"), None, reason=EXPIRED_REASON)
    _save(store, pe, when="14:07")
    assert _events(store, "sim-pe")[-1]["rederived"]["code_commit"] == "sim-commit-hotfix"


def test_the_same_version_on_time_is_not_marked(store, version):
    pe = _pe_notice()
    _save(store, pe, when="10:11")
    pe.status = "EXPIRED"
    pe.emit("IDEA_EXPIRED", at("10:40"), None, reason=EXPIRED_REASON)
    _save(store, pe, when="10:41")
    assert all("rederived" not in e for e in _events(store, "sim-pe"))
    assert "rederived" not in store.last_save


def test_a_new_version_after_it_went_live_or_on_a_new_idea_is_not_marked(store, version):
    """A v2 event whose bar is after v2's first save is a live decision of v2; a new idea has no earlier version."""
    pe = _pe_notice()
    _save(store, pe, when="10:11")
    version.update(rule="staged-v2@SIMULATED0002", commit="sim-commit-2")
    _save(store, _pe_notice_of("sim-pe-2"), when="13:30")       # v2 goes live at 13:30 (a new idea: nothing to mark)
    pe.status = "EXPIRED"
    pe.emit("IDEA_EXPIRED", at("14:30"), None, reason=EXPIRED_REASON)
    _save(store, pe, when="14:31")
    assert all("rederived" not in e for e in _events(store, "sim-pe") + _events(store, "sim-pe-2"))


def test_a_bar_that_closed_after_the_version_went_live_is_not_marked(store, version):
    """Batch 2 review (24 Oct): the bar's OPEN was compared with live_since, so after an in-session restart at 11:02
    the 11:01 one-minute bar (closed 11:02, decided by the new version) was marked re-derived. Old code: marked."""
    pe = _pe_notice()
    _save(store, pe, when="10:11")
    version.update(rule="staged-v2@SIMULATED0002", commit="sim-commit-2")
    _save(store, _pe_notice_of("sim-pe-2"), when="11:02")       # restart: v2 first saves at 11:02
    pe.status = "EXPIRED"
    pe.emit("IDEA_EXPIRED", at("11:01"), None, reason=EXPIRED_REASON)
    _save(store, pe, when="11:02:30")
    assert "rederived" not in _events(store, "sim-pe")[-1]
    assert "rederived" not in store.last_save


def test_the_mark_is_fixed_once_stored(store, version):
    pe = _pe_notice()
    _save(store, pe, when="10:11")
    with store.connect() as conn, pytest.raises(sqlite3.IntegrityError, match="append-only"):
        conn.execute("UPDATE idea_events SET rederived='{}' WHERE idea_id='sim-pe'")


def _pe_notice_of(idea_id: str):
    idea = _pe_notice()
    idea.idea_id = idea_id
    idea.contract = {**idea.contract, "tradingsymbol": "SIMY26NOV1220PE", "instrument_token": 9803, "label": "SIMY 1220 PE"}
    idea.symbol = "SIMY"
    idea.events.clear()
    idea.emit("APPROACHING", at("13:29"), 1225.0, level=1222.0, spot=1225.0, distance_atr=0.2, volume_ratio=2.0)
    return idea

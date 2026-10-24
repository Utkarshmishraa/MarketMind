"""T-1725: an APPROACHING-only notice lapses at its stated time, and the direction arbiter never counts a notice that
lapsed before the newer side posted. Live 23 Oct 2026 (read-only copy of the live orchestrator database): NIFTY 22700 CE
and SBILIFE 1660 CE notices carry IDEA_EXPIRED stamped 10:08 / 10:17 but saved (``detected_at``) at 14:07 / 14:09.
Root cause from the stored ``code_commit`` per event: the lapse rules (moved away / reversed, T-1428) first reached the
live engine with the 13:30 deploy, and the fast pass aborted until the 14:07 deploy (942b5d5f), so the first pass able to
apply them re-derived the morning's notices with their bar-time lapse; after 14:07 every lapse was saved 34-52 s after
its bar (AXISBANK 14:35:00 -> 14:35:52, the 15:00 cut-off -> 15:00:34-48). The residual defect fixed here: when the
lapse of an older notice and the opposite side's post arrive in ONE save (the reversal through the other previous-day
level is that side's own break), the post was written first while the notice was still stored APPROACHING, so the store
recorded a conflict against a notice that had already lapsed (the order of the batch decided it).
Every idea, bar and contract here is SIMULATED; no Kite, no network, no orders. The first test fails on the code before
the change; the other two pin the behaviour that must not change (a real pair, the on-time lapse)."""
from __future__ import annotations

from datetime import timedelta

import pytest

from orchestrator import aiad_validation
from orchestrator.ideas import direction_arbiter, params as ideas_params
from orchestrator.ideas.backtest_gate import Screen
from orchestrator.ideas.series import Bar
from orchestrator.ideas.staged import simulate_staged, staged_defaults
from orchestrator.ideas.store import IdeaStore
from orchestrator.tests.test_monitor_links import at, make_idea
from orchestrator.tests.test_staged_alerts import CONTRACTS, PREV, at as staged_at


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
    idea = make_idea("sim-pe", "SIMX26NOV1220PE", 9802, "10:10", status=status)
    idea.family = "STAGED_BREAKDOWN"
    idea.contract = {**idea.contract, "option_type": "PE", "label": "SIMX 1220 PE"}
    idea.events.clear()
    idea.emit("APPROACHING", at("10:10"), 1225.0, level=1222.0, spot=1225.0, distance_atr=0.2, volume_ratio=2.0)
    return idea


def _ce_post(when: str):
    idea = make_idea("sim-ce", "SIMX26NOV1250CE", 9801, when, status="PENDING")
    idea.contract = {**idea.contract, "label": "SIMX 1250 CE"}
    return idea


def _conflicts(store) -> list[dict]:
    with store.connect() as conn:
        return [dict(r) for r in conn.execute("SELECT * FROM idea_direction_conflicts")]


def test_notice_lapsed_in_the_same_save_before_the_post_is_no_conflict(store):
    """The PE notice (stored 10:10) reverses at 12:30 (a close above the previous-day high); the CE posts at 12:40 and
    both arrive in one save, the post first (the order a pass returns them in). Old: a conflict was recorded against the
    lapsed notice and the CE IDEA carried a CONFLICT label."""
    pe = _pe_notice()
    _save(store, pe, when="10:11")
    pe.status = "EXPIRED"
    pe.emit("IDEA_EXPIRED", at("12:30"), None, reason="Reversed: price closed above the previous-day high")
    ce = _ce_post("12:40")
    _save(store, ce, pe, when="12:41")
    assert _conflicts(store) == []
    assert store.idea("sim-pe")["status"] == "EXPIRED"
    detail = next(e for e in store.idea("sim-ce")["events"] if e["type"] == "IDEA")["detail"]
    assert direction_arbiter.CONFLICT_KEY not in detail


def test_notice_that_lapses_after_the_post_still_conflicts(store):
    """The other order of events in one save: the notice was still live when the CE posted (12:40) and lapsed only at
    12:45 (a catch-up pass). That pair is real and is recorded, as before."""
    pe = _pe_notice()
    _save(store, pe, when="10:11")
    pe.status = "EXPIRED"
    pe.emit("IDEA_EXPIRED", at("12:45"), None, reason="Expired: price moved away from the level")
    _save(store, _ce_post("12:40"), pe, when="12:46")
    rows = _conflicts(store)
    assert [(r["idea_id"], r["other_idea_id"]) for r in rows] == [("sim-ce", "sim-pe")]


def test_notice_lapses_on_the_first_pass_after_its_stated_time():
    """Fixed clock: a CE notice whose price then closes below the previous-day low ends on the first pass whose clock
    has passed that minute, stamped with that minute; a pass one minute earlier still shows it APPROACHING."""
    params = staged_defaults()
    bars, clock = [], staged_at("09:15")
    while clock < staged_at("11:00"):
        price = 99.5 if staged_at("10:00") <= clock < staged_at("10:30") else 97.0
        if clock >= staged_at("10:40"):
            price = PREV.low - 1.0   # the reversal: closes below the previous-day low from 10:40
        volume = 6000 if staged_at("10:00") <= clock < staged_at("10:05") else 1000
        bars.append(Bar(clock, price, price + 0.02, price - 0.02, price, volume))
        clock += timedelta(minutes=1)

    def notice(now):
        ideas = simulate_staged("X", PREV, bars, CONTRACTS, lambda c: [], params, now=now)
        return next(i for i in ideas if i.contract["option_type"] == "CE")

    before = notice(staged_at("10:40"))   # the 10:40 bar has not closed yet
    assert before.status == "APPROACHING"
    after = notice(staged_at("10:41"))    # the next pass after the 10:40 bar closed
    assert after.status == "EXPIRED" and after.events[-1].type == "IDEA_EXPIRED"
    assert after.events[-1].at == staged_at("10:41")

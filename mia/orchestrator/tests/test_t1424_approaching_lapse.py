"""T-1424: a staged idea that only ever reached APPROACHING must end. Live 22 Oct 2026 DRREDDY 1250 CE was APPROACHING
at 11:25, never posted an IDEA and was still APPROACHING at the close (and on the next morning's Desk). It now ends at
the lane's entry cut-off (config/ideas.yaml ``staged.idea_expiry``, the same cut-off an untriggered PENDING idea expires
at) with a plain reason, and stops counting as a live idea for the direction arbiter (T-1353) once stored.
Every bar, contract and idea here is SIMULATED; no Kite, no network, no orders. Each test fails on the code before."""
from __future__ import annotations

from datetime import time, timedelta

import pytest

from orchestrator import aiad_validation
from orchestrator.ideas import direction_arbiter, params as ideas_params
from orchestrator.ideas.backtest_gate import Screen
from orchestrator.ideas.lifecycle import Idea
from orchestrator.ideas.series import IST, Bar
from orchestrator.ideas.staged import APPROACHING_EXPIRED_REASON, simulate_staged, staged_defaults
from orchestrator.ideas.store import IdeaStore
from orchestrator.tests.test_staged_alerts import CONTRACTS, DAY, PREV, at

PARAMS = staged_defaults()
CUTOFF = at(ideas_params.staged_time(PARAMS, "idea_expiry", DAY).strftime("%H:%M"))


def spot_bars(end: str) -> list[Bar]:
    """Previous-day high 100, ATR 4: the close climbs to 99.5 (within 0.25 ATR of the level) on a volume surge in the
    10:00-10:04 window and never breaks 100, so the idea stays an APPROACHING notice only."""
    bars, clock = [], at("09:15")
    while clock <= at(end):
        price = 99.5 if clock >= at("10:00") else 97.0
        volume = 6000 if at("10:00") <= clock < at("10:05") else 1000
        bars.append(Bar(clock, price, price + 0.02, price - 0.02, price, volume))
        clock += timedelta(minutes=1)
    return bars


def run(end: str, now=None) -> list[Idea]:
    return simulate_staged("X", PREV, spot_bars(end), CONTRACTS, lambda c: [], PARAMS, now=now)


def ce(ideas: list[Idea]) -> Idea:
    (idea,) = [i for i in ideas if i.contract["option_type"] == "CE"]
    return idea


def test_approaching_lapse_stays_approaching_before_the_cutoff():
    idea = ce(run("14:29", now=at("14:30")))
    assert idea.status == "APPROACHING" and [e.type for e in idea.events] == ["APPROACHING"]


def test_approaching_lapse_full_session_ends_at_the_lane_cutoff_with_a_plain_reason():
    idea = ce(run("15:29"))
    assert idea.status == "EXPIRED"                                   # old: still APPROACHING at the close
    assert [e.type for e in idea.events] == ["APPROACHING", "IDEA_EXPIRED"]
    end = idea.events[-1]
    assert end.at == CUTOFF and end.price is None                     # no entry was ever posted
    assert end.detail["reason"] == APPROACHING_EXPIRED_REASON == "Expired: the entry was never reached"


def test_approaching_lapse_live_pass_after_the_cutoff_expires_even_if_bars_lag():
    idea = ce(run("14:40", now=CUTOFF + timedelta(minutes=2)))
    assert idea.status == "EXPIRED" and idea.events[-1].at == CUTOFF


def test_approaching_lapse_keeps_the_notice_event_id():
    early, late = ce(run("11:29", now=at("11:30"))), ce(run("15:29"))
    assert late.idea_id == early.idea_id and late.events[0].event_id == early.events[0].event_id


def test_approaching_lapse_cutoff_comes_from_config_not_code(monkeypatch):
    params = {**PARAMS, "idea_expiry": "14:50"}
    idea = ce(simulate_staged("X", PREV, spot_bars("15:29"), CONTRACTS, lambda c: [], params))
    assert idea.events[-1].at == at("14:50")


# ── stored: the expired notice is no longer a live idea for the direction arbiter (T-1353) ──────────────────────────

@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(aiad_validation, "submit_idea", lambda *a, **k: None)
    real = ideas_params.load_params()
    monkeypatch.setattr(ideas_params, "load_params", lambda path=None: {**real, "direction_arbiter": {"rule": "off"}})
    s = IdeaStore(tmp_path / "o.sqlite3", "LIVE")
    s.initialize()
    return s


def _pe(when: str) -> Idea:
    contract = {"tradingsymbol": "X26OCT95PE", "instrument_token": 9802, "underlying": "X", "expiry": "2026-10-27",
                "expiry_display": "27 Oct 2026", "strike": 95.0, "strike_display": "95", "option_type": "PE", "lot_size": 100, "exchange": "NFO", "label": "X 95 PE (SIMULATED)",
                "display_name": "X 95 PE (SIMULATED)"}
    idea = Idea(idea_id="x-pe", kind="OPTION", symbol="X", side="BUY", family="STAGED_BREAKDOWN", horizon="OPTION",
                entry=10.0, entry_at=at(when), stop=8.0, targets=[11.0, 12.0, 13.0], reasons=["SIMULATED"],
                opened_session=DAY, contract=contract, status="PENDING")
    idea.emit("IDEA", at(when), 10.0, horizon="OPTION", stop=8.0, targets=[11.0, 12.0, 13.0], reasons=["SIMULATED"],
              underlying_invalidation=None, score=None, condition="above", cycle=1)
    return idea


def _save(store, *ideas, when: str):
    verdict = {"verdict": "ELIGIBLE", "source": "SIMULATED_TEST_FIXTURE", "code": "SIMULATED_ELIGIBLE_INPUT"}
    screen = Screen(True, {e.event_id: dict(verdict) for i in ideas for e in i.events}, {}, set())
    return store.save_ideas(list(ideas), screen=screen, detected_at=at(when))


def test_approaching_lapse_stored_notice_ends_and_stops_counting_for_the_direction_arbiter(store):
    _save(store, ce(run("11:29", now=at("11:30"))), when="11:30")
    notice = ce(run("15:29"))
    _save(store, notice, when="15:01")
    assert store.idea(notice.idea_id)["status"] == "EXPIRED"          # old: APPROACHING into the next day
    pe = _pe("15:05")
    _save(store, notice, pe, when="15:06")
    evidence = next(e for e in store.idea("x-pe")["events"] if e["type"] == "IDEA")["detail"].get("evidence") or {}
    assert evidence.get(direction_arbiter.CONFLICT_KEY) is None       # old: "CONFLICT: a CE idea ... is live since"


def test_approaching_lapse_cutoff_is_a_clock_time_of_the_session():
    assert CUTOFF.tzinfo is IST and CUTOFF.date() == DAY and CUTOFF.time() == ideas_params.staged_time(PARAMS, "idea_expiry", DAY)

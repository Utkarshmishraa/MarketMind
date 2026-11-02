"""T-2014 (expert review 26 Oct 2026 #6): 10 PE ideas at 09:xx then 21 CE at 10:xx were one market bet copied across
40 names. Now at most ``side_cap.max_open_same_side`` (3) option ideas of one direction are raised and live at a time
across all underlyings (the next is information only, reason SIDE_CAP), and the direction filter
(``intraday_regime.hold_against``) ships ON. Every idea, contract and regime here is SIMULATED (fixed clock via ``at``);
no Kite, no network, no orders. Each test fails on the code before the change."""
from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from ideas import aiad_validation, regime_vocab
from ideas.ideas import direction_arbiter, intraday_regime, params as ideas_params
from ideas.ideas.backtest_gate import Screen
from ideas.ideas.store import IdeaStore
from ideas.tests.test_monitor_links import at, make_idea

STATUSES = ["PENDING_APPROVAL", "ALERT_ONLY", "HELD_BACKTEST", "LAPSED"]


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(aiad_validation, "submit_idea", lambda *a, **k: None)
    s = IdeaStore(tmp_path / "o.sqlite3", "LIVE")
    s.initialize()
    return s


def _config(monkeypatch, cap: dict | None = None, hold_against: bool = True) -> None:
    real = ideas_params.load_params()
    monkeypatch.setattr(ideas_params, "load_params", lambda path=None: {
        **real, "intraday_regime": {"max_age_minutes": 15, "hold_against": hold_against},
        "side_cap": cap if cap is not None else real["side_cap"]})


def _screen(*ideas) -> Screen:
    verdict = {"verdict": "ELIGIBLE", "source": "SIMULATED_TEST_FIXTURE", "code": "SIMULATED_ELIGIBLE_INPUT"}
    return Screen(True, {e.event_id: dict(verdict) for i in ideas for e in i.events}, {}, set())


def _save(store, *ideas, when: str = "10:06"):
    return store.save_ideas(list(ideas), screen=_screen(*ideas), detected_at=at(when))


def _option(n: int, side: str = "PE", status: str = "PENDING", when: str = "10:05"):
    idea = make_idea(f"sim-{side}-{n}", f"SIM{n}26NOV100{side}", 9900 + n + (0 if side == "CE" else 50), when,
                     status=status)
    idea.family = "STAGED_BREAKOUT" if side == "CE" else "STAGED_BREAKDOWN"
    idea.contract = {**idea.contract, "option_type": side, "label": f"SIM{n} 100 {side}"}
    return idea


def _inbox(store, idea_id: str) -> list[tuple[str, str, str, dict]]:
    rows = store.inbox.select(statuses=STATUSES, limit=500)
    return [(r["payload"]["event_type"], r["status"], r["title"], r["payload"]) for r in rows
            if r["payload"].get("idea_id") == idea_id]


def test_side_cap_fourth_same_side_option_idea_is_information_only(store, monkeypatch):
    _config(monkeypatch)
    pes = [_option(n) for n in range(1, 6)]
    _save(store, *pes)
    statuses = [_inbox(store, i.idea_id)[0][1] for i in pes]
    assert statuses == ["PENDING_APPROVAL"] * 3 + ["ALERT_ONLY"] * 2   # old: all five PENDING_APPROVAL
    etype, status, title, payload = _inbox(store, "sim-PE-4")[0]
    assert "SIDE CAP" in title
    fact = payload[direction_arbiter.SIDE_CAP_KEY]
    assert fact["reason"] == direction_arbiter.SIDE_CAP_REASON and fact["open_same_side"] == 3
    assert fact["max_open_same_side"] == 3 and fact["direction"] == "bearish"
    assert store.last_save["side_capped"] == ["sim-PE-4", "sim-PE-5"]


def test_side_cap_counts_one_direction_only_and_frees_a_slot_when_an_idea_ends(store, monkeypatch):
    _config(monkeypatch)
    pes = [_option(n) for n in range(1, 4)]
    _save(store, *pes)
    ce = _option(1, side="CE")
    _save(store, ce)
    assert _inbox(store, ce.idea_id)[0][1] == "PENDING_APPROVAL"    # the other direction has its own slots
    pes[0].status = "STOPPED"
    _save(store, pes[0], when="10:20")
    later = _option(9, when="10:25")
    _save(store, later, when="10:26")
    assert _inbox(store, later.idea_id)[0][1] == "PENDING_APPROVAL"  # one PE ended: a slot is free again


def test_side_cap_is_decided_again_on_a_later_entry_event(store, monkeypatch):
    # owner 30 Oct 2026: the cap is no longer sticky (it was decided once per idea, so this stayed ALERT_ONLY)
    _config(monkeypatch)
    pes = [_option(n) for n in range(1, 5)]
    _save(store, *pes)
    pes[0].status = "STOPPED"
    _save(store, pes[0], when="10:20")
    fourth = pes[3]
    fourth.status = "ACTIVE"
    fourth.emit("ACTIVATED", at("10:30"), 10.0, stop=8.0, targets=[11.0, 12.0, 13.0])   # the IDEA card's levels
    _save(store, fourth, when="10:31")
    rows = {etype: status for etype, status, _, _ in _inbox(store, fourth.idea_id)}
    # the freed slot re-decided the new ACTIVATED; T-2692: the 10:05 IDEA card is not re-offered at 10:20 (15 min after
    # its bar, past the 5-min entry-age limit), it stays information only
    assert rows == {"IDEA": "ALERT_ONLY", "ACTIVATED": "PENDING_APPROVAL"}


def test_side_cap_off_changes_nothing(store, monkeypatch):
    _config(monkeypatch, cap={"enabled": False, "max_open_same_side": 3})
    pes = [_option(n) for n in range(1, 6)]
    _save(store, *pes)
    assert {_inbox(store, i.idea_id)[0][1] for i in pes} == {"PENDING_APPROVAL"}


def test_side_cap_settings_unreadable_or_invalid_stays_on():
    assert direction_arbiter.side_cap_settings({}) == {"enabled": True, "max_open_same_side": 3}
    assert direction_arbiter.side_cap_settings({"side_cap": {"max_open_same_side": 0}}) == \
        direction_arbiter.SIDE_CAP_DEFAULTS
    assert direction_arbiter.side_cap_settings({"side_cap": {"enabled": False, "max_open_same_side": 5}}) == \
        {"enabled": False, "max_open_same_side": 5}


def test_shipped_config_turns_the_cap_and_the_direction_filter_on():
    shipped = yaml.safe_load(Path(ideas_params.DEFAULT_PATH).read_text(encoding="utf-8"))
    assert shipped["side_cap"] == {"enabled": True, "max_open_same_side": 3}
    assert shipped["intraday_regime"]["hold_against"] is True       # old: False (direction filter off)


def test_direction_filter_on_by_default_holds_an_idea_against_the_nifty_side(store, monkeypatch):
    real = ideas_params.load_params()
    monkeypatch.setattr(ideas_params, "load_params", lambda path=None: dict(real))   # the shipped config
    store.regime_source = lambda: regime_vocab.evidence_regime({"regime": "BREAKDOWN_FORMING",
                                                                "confidence": "MODERATE"}, at("10:03").isoformat())
    ce, pe = _option(1, side="CE"), _option(2, side="PE")
    _save(store, ce, pe)
    etype, status, title, payload = _inbox(store, ce.idea_id)[0]
    assert status == "ALERT_ONLY" and "AGAINST MARKET (held)" in title   # old: PENDING_APPROVAL
    assert payload[intraday_regime.INTRADAY_KEY]["held"] is True
    assert _inbox(store, pe.idea_id)[0][1] == "PENDING_APPROVAL"       # with the market: raised

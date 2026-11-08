"""T-2014 (expert review 26 Oct 2026 #6): an idea against the market regime is labelled; the regime hold is deleted with
the old option lanes (owner 8 Nov 2026), so it is a label only. T-3093 (owner 6 Nov 2026): the same-side cap is deleted.
These fixtures save SIMULATED ideas (fixed clock via ``at``). No Kite, no orders."""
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


def _config(monkeypatch) -> None:
    real = ideas_params.load_params()
    monkeypatch.setattr(ideas_params, "load_params", lambda path=None: {
        **real, "intraday_regime": {"max_age_minutes": 15}})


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


def test_shipped_config_has_no_regime_hold_and_no_same_side_limit():
    shipped = yaml.safe_load(Path(ideas_params.DEFAULT_PATH).read_text(encoding="utf-8"))
    assert "side_cap" not in shipped                                # T-3093 (owner 6 Nov 2026): deleted
    assert "hold_against" not in shipped["intraday_regime"]         # owner 8 Nov 2026: the regime hold is deleted


def test_an_idea_against_the_nifty_side_is_labelled_and_still_raised(store, monkeypatch):
    real = ideas_params.load_params()
    monkeypatch.setattr(ideas_params, "load_params", lambda path=None: dict(real))   # the shipped config
    store.regime_source = lambda: regime_vocab.evidence_regime({"regime": "BREAKDOWN_FORMING",
                                                                "confidence": "MODERATE"}, at("10:03").isoformat())
    ce, pe = _option(1, side="CE"), _option(2, side="PE")
    _save(store, ce, pe)
    etype, status, title, payload = _inbox(store, ce.idea_id)[0]
    assert status == "PENDING_APPROVAL" and "AGAINST MARKET" in title and "(held)" not in title   # old: ALERT_ONLY
    assert payload[intraday_regime.INTRADAY_KEY]["alignment"] == intraday_regime.AGAINST
    assert "AGAINST MARKET" not in _inbox(store, pe.idea_id)[0][2]   # with the market: no against line

"""T-2497 (risk framework audit, 31 Oct 2026): regression tests for the enforcement gaps the audit fixed.

Each test fails on the code before its fix. Fixed values, SIMULATED cards only; no Kite, no network, no orders."""
from __future__ import annotations

import pytest

from ideas.ideas import desk_action
from ideas.tests.test_t2111_desk_action import take_card


@pytest.fixture(autouse=True)
def _no_idea_cost(monkeypatch):
    """T-3153's cost figure is its own test's (test_t3153); here the verdict's other words are compared whole."""
    from ideas.ideas import desk_action as _desk
    monkeypatch.setattr(_desk, "plan_cost", lambda item, costs=None: None)


@pytest.fixture(autouse=True)
def _paper_switch_off(monkeypatch):
    monkeypatch.delenv("OPTION_PAPER_ONLY", raising=False)


# ── F1: the Desk's Ready to take never offers a card the approve route can never release ─────────────────────────────

def test_a_card_with_incoherent_levels_is_watch_not_ready_to_take():
    """Old code: a long whose stop sits ABOVE its entry (blocked_by INVALID_LEVELS, approval REFUSED) but whose live
    price is between the stop and T2 passed every risk-gate check and read TAKE (and sounded READY_TO_TAKE)."""
    card = take_card(payload__detail={"stop": 121.0, "targets": [150.0, 170.0]})
    card["blocked_by"] = ["INVALID_LEVELS"]
    card["levels_issue"] = "STOP_NOT_BELOW_ENTRY"
    out = desk_action.verdict(card, "items", advisory=True)
    assert out["desk_action"] == "WATCH"
    assert out["watch_reason"] == "Card levels are not coherent: STOP_NOT_BELOW_ENTRY"


def test_a_card_the_approval_decision_refuses_is_watch_with_that_reason():
    """Old code: an entry card with no event time (approval never: its age cannot be checked) read TAKE."""
    card = take_card()
    never = "event time missing: the card's age cannot be checked (and it never lapses)"
    card["approval"] = {"state": "REFUSED", "never": [never], "override": []}
    out = desk_action.verdict(card, "items", advisory=True)
    assert out == {"desk_action": "WATCH", "watch_reason": f"Not approvable: {never}",
                   "backtest_advisory": out["backtest_advisory"]}


def test_any_other_blocked_by_code_is_watch():
    card = take_card()
    card["blocked_by"] = ["GATE_ERROR"]
    assert desk_action.verdict(card, "items", advisory=True)["watch_reason"] == "Not approvable: GATE_ERROR"


def test_an_approvable_card_stays_ready_to_take():
    card = take_card()
    card["approval"] = {"state": "OK", "never": [], "override": []}
    card["blocked_by"] = []
    assert desk_action.verdict(card, "items", advisory=True)["desk_action"] == "TAKE"


def test_the_refusal_is_counted_as_a_failed_risk_check_in_why_none():
    card = take_card()
    card["blocked_by"] = ["INVALID_LEVELS"]
    assert desk_action._judge(card, "items", True)[1] == "risk"


# ── F2: the Desk's liquidity check passes only an OK quote (fail closed) ─────────────────────────────────────────────

@pytest.mark.parametrize("verdict", [None, "", "STALE", "UNKNOWN"])
def test_a_quote_without_an_ok_verdict_is_never_liquid(verdict):
    """Old code: liquidity_check returned (True, "Liquid ...") for ANY verdict other than THIN / NO_QUOTE, so a quote
    block with a missing or unknown verdict passed (fail open)."""
    card = take_card(liquidity__verdict=verdict)
    passes, words = desk_action.liquidity_check(card)
    assert passes is False and words == f"No live quote: liquidity verdict {verdict or 'missing'}"
    out = desk_action.verdict(card, "items", advisory=True)
    assert out["desk_action"] == "WATCH" and desk_action._judge(card, "items", True)[1] == "liquidity"


# ── F4: the staged loss filters cannot be switched off by a typo in ideas.yaml ───────────────────────────────────────

def test_the_shipped_loss_filter_mode_is_a_known_word_and_its_filters_are_in_force():
    """loss_filters.settings() reads an unknown mode (a typo such as 'enforced') as OFF: every filter silently stops.
    The code is in the backtest gate's implementation hash (backtest/core/gate_store.py), so the guard is on the
    shipped config instead: the mode must be a known word, and an enforce / shadow mode must yield its enabled filters."""
    from ideas.ideas import loss_filters
    from ideas.ideas.params import load_params
    raw = load_params()["staged"]["loss_filters"]
    assert raw.get("mode") in loss_filters.MODES, f"staged.loss_filters.mode {raw.get('mode')!r} is not a known mode"
    if raw["mode"] != "off":
        cfg = loss_filters.settings(load_params()["staged"])
        assert cfg["mode"] == raw["mode"]
        enabled = {n for n in loss_filters.NAMES if isinstance(raw.get(n), dict) and raw[n].get("enabled")}
        assert enabled and enabled <= set(cfg)

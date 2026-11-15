"""T-1775 (review MM-02, lead decision 24 Oct, owner delegated): an ESSENTIAL check that cannot be verified refuses
approval, and no written reason releases it. Essential = risk.yaml idea_gate.non_overridable_checks (market session,
F&O ban status, live quote vs card, contract facts / expiry) plus the card's event time (its age). Before, every
risk-gate UNAVAILABLE and a missing event time were approvable with a reason. Quality checks (volume, OI, spread,
chase) keep the written-reason override (owner 22 Oct). Through the real approve route; SIMULATED cards, temp SQLite.
"""
from __future__ import annotations

import pytest

from ideas.ideas import risk_gate

from shared.contracts import risk_rules
from ideas.tests.test_t362_fail_closed import NIFTY, OVERRIDE, app, verify, card, seed  # noqa: F401


def essentials_verified(monkeypatch) -> None:
    """For tests that isolate another approval rule on a fixture without a ban list, contract expiry or timed quote:
    the essential checks report a labelled SIMULATED PASS (else T-1775 refuses the card before the rule is reached)."""
    for name in risk_rules.load_config()[0]["idea_gate"]["non_overridable_checks"]:
        monkeypatch.setitem(risk_gate.CHECKS, name, lambda *_a, _n=name, **_k: risk_gate._check(
            _n, "PASS", reason="SIMULATED_TEST_FIXTURE: essential input verified"))


def _cannot_run(*_args, **_kwargs):
    raise RuntimeError("SIMULATED: input unavailable")


def _refused_even_with_a_reason(client, eid):
    shown = card(client, eid)
    assert shown["approval"]["state"] == "REFUSED", shown["approval"]
    for body in (None, OVERRIDE):
        response = verify(client, eid, body)
        assert response.status_code == 409, response.text
    return shown


@pytest.mark.parametrize("check", ["market_session", "fo_ban", "quote_vs_levels", "expiry"])
def test_an_essential_check_that_cannot_run_refuses_approval_with_no_override(app, monkeypatch, check):  # noqa: F811
    client, store, _ = app
    assert check in risk_rules.load_config()[0]["idea_gate"]["non_overridable_checks"]
    monkeypatch.setitem(risk_gate.CHECKS, check, _cannot_run)
    seed(store, f"e-{check}")
    shown = _refused_even_with_a_reason(client, f"e-{check}")
    assert any("not overridable" in line and check in line for line in shown["approval"]["never"])


def test_missing_contract_facts_refuse_approval(app):  # noqa: F811
    client, store, _ = app
    seed(store, "facts", contract={k: v for k, v in NIFTY.items() if k != "expiry"})
    _refused_even_with_a_reason(client, "facts")


def test_a_card_without_an_event_time_refuses_approval(app):  # noqa: F811
    client, store, _ = app
    seed(store, "noage", at=None)
    shown = _refused_even_with_a_reason(client, "noage")
    assert any("event time missing" in line for line in shown["approval"]["never"])


def test_a_quality_check_that_cannot_run_is_watch_only_and_never_approvable(app, monkeypatch):  # noqa: F811
    """T-2127 (29 Oct): approval accepts only a TAKE card; the written-reason override path is retired, so a card whose
    quality check cannot run is refused with or without a reason."""
    client, store, _ = app
    monkeypatch.setitem(risk_gate.CHECKS, "option_volume", _cannot_run)
    seed(store, "quality")
    assert verify(client, "quality").status_code == 409
    refused = verify(client, "quality", OVERRIDE)
    assert refused.status_code == 409 and "Watch only" in refused.text

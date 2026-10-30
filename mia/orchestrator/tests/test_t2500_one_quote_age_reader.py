"""T-2500 item 2: one reader for the 60 s live-quote age rule (ideas.yaml approval_quote.max_quote_age_seconds). The
IDEAS_QUOTE_MAX_AGE_SECONDS variable is retired; a missing or invalid value fails CLOSED (no silent 60 s)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from orchestrator.ideas import liquidity, params, risk_gate

NOW = datetime(2026, 11, 2, 10, 30, tzinfo=timezone.utc)


def _quote(age_s: float) -> dict:
    return {"source": "KITE_LIVE", "timestamp": (NOW - timedelta(seconds=age_s)).isoformat(), "ltp": 100.0}


def test_the_value_comes_from_ideas_yaml_and_is_unchanged():
    assert params.quote_max_age_seconds() == 60.0


@pytest.mark.parametrize("block", [{}, {"max_quote_age_seconds": None}, {"max_quote_age_seconds": 0},
                                   {"max_quote_age_seconds": -5}, {"max_quote_age_seconds": "60"},
                                   {"max_quote_age_seconds": True}, {"max_quote_age_seconds": float("inf")}])
def test_a_missing_or_invalid_value_raises(block):
    with pytest.raises(params.QuoteAgeNotConfigured):
        params.quote_max_age_seconds(block)


def test_the_environment_variable_no_longer_changes_the_rule(monkeypatch):
    monkeypatch.setenv("IDEAS_QUOTE_MAX_AGE_SECONDS", "5")
    assert params.quote_max_age_seconds() == 60.0
    assert liquidity.quote_freshness(_quote(30), NOW)[0] is None


def test_the_risk_gate_fails_closed_without_a_configured_limit():
    context = {"quote_required": True, "quote": {"as_of": NOW.isoformat(), "ltp": 100.0}, "now": NOW,
               "approval_quote": {"max_entry_drift_percent": 10.0}}   # no max_quote_age_seconds
    out = risk_gate._quote("quote_vs_levels", context)
    assert out["status"] == "UNAVAILABLE" and "not configured" in out["reason"]   # was: PASS with a silent 60 s
    context["approval_quote"]["max_quote_age_seconds"] = 60
    assert risk_gate._quote("quote_vs_levels", context) is context["quote"]


def test_the_liquidity_rules_fail_closed_without_a_configured_limit(monkeypatch):
    def none(block=None):
        raise params.QuoteAgeNotConfigured("not set")
    monkeypatch.setattr(liquidity, "quote_max_age_seconds", none)
    why, _age, _at = liquidity.quote_freshness(_quote(1), NOW)
    assert why and "not configured" in why
    assert liquidity.read_state((_quote(1), None), NOW)[0] is False
    assert liquidity.closed_at(_quote(1), NOW) is None


def test_no_code_reads_the_retired_variable():
    root = Path(__file__).resolve().parents[2]
    hits = [str(p.relative_to(root)) for p in root.rglob("*.py")
            if "tests" not in p.parts and ".venv" not in p.parts and "node_modules" not in p.parts
            and "IDEAS_QUOTE_MAX_AGE_SECONDS" in p.read_text(encoding="utf-8", errors="ignore")
            and "getenv" in p.read_text(encoding="utf-8", errors="ignore")
            and "IDEAS_QUOTE_MAX_AGE_SECONDS\"" in p.read_text(encoding="utf-8", errors="ignore")]
    assert hits == []

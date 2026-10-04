"""T-178: evidence for AIAD's grounded dashboard/idea explanations (SIMULATED data)."""
import json

from orchestrator import explain


def test_clean_drops_credentials_and_renames_harmless_session_keys():
    out = explain.clean({"api_key": "x", "access_token": "y", "kite_secret": "z", "instrument_token": "256265",
                         "session_state": "OPEN", "opened_session": "2026-10-05", "nested": {"authorization": "b", "ok": 1}})
    assert "api_key" not in out and "access_token" not in out and "kite_secret" not in out
    assert out["instrument_token"] == "256265" and out["opened_session"] == "2026-10-05"
    assert out["sess_state"] == "OPEN" and out["nested"] == {"ok": 1}


def test_fit_keeps_the_important_sections_within_budget():
    big = {"operations": "x" * 5000, "signals": "y" * 5000, "market": ["z" * 200] * 40,
           "latest_decision": {"decision": "NO_TRADE", "blocks": ["PROVIDER_DISAGREEMENT"]}, "release": {"status": "BLOCKED"}}
    ev = explain.dashboard_evidence(big)
    assert len(json.dumps(ev)) <= explain.MAX_CHARS
    assert ev["latest_decision"]["decision"] == "NO_TRADE" and ev["release"]["status"] == "BLOCKED"

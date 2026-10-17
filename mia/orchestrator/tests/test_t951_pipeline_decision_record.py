"""T-951: the NIFTY decision record keeps block CODES in risk.reasons and stores the option-evidence reason.
SIMULATED decisions only.

15-16 Oct: on a cycle without blocks engine.py wrote the first two reason sentences into risk.reasons, so T-928's study
read 47 ALLOWED cycles as blocked; and why the option evidence was unavailable was not stored with the decision."""
from __future__ import annotations

import json
from datetime import datetime, timezone

from orchestrator.tests.test_t409_nifty_context import _analysis, _decide, _kite_only


def _stored(repo, decision_id):
    with repo.connect() as conn:
        return json.loads(conn.execute("SELECT payload_json FROM decisions WHERE id = ?", (decision_id,)).fetchone()[0])


def test_a_cycle_without_blocks_records_no_block_codes(tmp_path):
    """Old code: risk.reasons == ['CE bias', 'Single live source: Kite ...'] (sentences, read as blocks)."""
    decision, repo = _decide(tmp_path, _kite_only(datetime.now(timezone.utc)), _analysis(risk_decision="ALLOWED"))
    assert decision["risk"]["reasons"] == []
    assert decision["risk"]["evaluation"] == "ALLOWED"
    assert "CE bias" in decision["risk"]["explanations"]
    assert decision["reasons"][0] == "CE bias"                 # the top-level reasons keep their meaning
    assert _stored(repo, decision["decision_id"])["risk"]["reasons"] == []


def test_block_codes_stay_in_reasons_and_sentences_go_to_explanations(tmp_path):
    analysis = _analysis(risk_decision="BLOCKED")
    analysis["risk"]["blocks"] = ["WEAK_DIRECTION_SIGNAL", "OPTION_PREMIUM_UNAVAILABLE"]
    decision, _ = _decide(tmp_path, _kite_only(datetime.now(timezone.utc)), analysis)
    assert decision["risk"]["reasons"] == ["WEAK_DIRECTION_SIGNAL", "OPTION_PREMIUM_UNAVAILABLE"]
    assert all(not r.isupper() for r in decision["risk"]["explanations"])
    assert "WEAK_DIRECTION_SIGNAL" in decision["reasons"]      # unchanged: codes are also listed with the reasons


def test_the_option_evidence_reason_is_stored_with_the_decision(tmp_path):
    """Old code: decision['risk'] had no option_evidence (T-949 had to infer the 213 wrongly rejected chains)."""
    analysis = _analysis(insight_option_evidence={
        "status": "UNAVAILABLE", "reason": "Insight option chain failed: ReadTimeout", "block": "CONTRACT_FACTS_EARLY"})
    decision, repo = _decide(tmp_path, _kite_only(datetime.now(timezone.utc)), analysis)
    expected = {"status": "UNAVAILABLE", "reason": "Insight option chain failed: ReadTimeout", "block": "CONTRACT_FACTS_EARLY"}
    assert decision["risk"]["option_evidence"] == expected
    assert _stored(repo, decision["decision_id"])["risk"]["option_evidence"] == expected


def test_valid_option_evidence_is_stored_as_its_status_only(tmp_path):
    analysis = _analysis(insight_option_evidence={"status": "VALID", "premium": 120.5, "lot_size": 65})
    decision, _ = _decide(tmp_path, _kite_only(datetime.now(timezone.utc)), analysis)
    assert decision["risk"]["option_evidence"] == {"status": "VALID"}


def test_a_cycle_without_analysis_has_no_block_codes_and_says_why(tmp_path):
    """Old code: risk.reasons held 'Analysis unavailable: ...' sentences."""
    decision, _ = _decide(tmp_path, _kite_only(datetime.now(timezone.utc)),
                          {"status": "UNAVAILABLE", "reason": "No 5m candles returned from Zerodha"})
    assert decision["decision"] == "NO_TRADE" and decision["risk"]["status"] == "WAIT"
    assert decision["risk"]["reasons"] == [] and decision["risk"]["option_evidence"] is None
    assert "Analysis unavailable: No 5m candles returned from Zerodha" in decision["risk"]["explanations"]
    assert "Analysis unavailable: No 5m candles returned from Zerodha" in decision["reasons"]

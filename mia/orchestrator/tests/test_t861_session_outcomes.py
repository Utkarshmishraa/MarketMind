"""T-861 (16 Oct 2026 live: all 41 decided ideas in regime UNKNOWN, taken_vs_not UNAVAILABLE). SIMULATED fixtures only.

Regime: LIVE ideas carry regime_vocab.evidence_regime (canonical / native / ...), never 'market_regime', which the old
code read. Take: no card was approved, so no link existed; the Trade Tracker's personal positions now give a derived
SESSION_MATCH (one idea, one position, same contract and side, first fill at or after the alert)."""
from __future__ import annotations

from datetime import datetime

from orchestrator import regime_vocab
from orchestrator import session_outcomes as so
from orchestrator.ideas import personal_match
from orchestrator.ideas.series import IST
from orchestrator.tests.test_t236_session_outcomes import ACT, DAY, STOP, T1, at, by_id, make, store
from replay_lab.outcomes import load_costs

NOW = datetime.combine(DAY, datetime.strptime("15:30", "%H:%M").time(), IST)


def outcome(idea_id, first, regime):
    return {"idea_id": idea_id, "session": DAY.isoformat(), "family": "STAGED_BREAKOUT", "symbol": "X",
            "first_outcome": first, "mfe_r": 1.0, "mae_r": 0.2, "minutes_to_outcome": 10.0, "closed": True,
            "entry_price": 5.1, "initial_stop": 4.2, "target_1": 6.0, "regime": regime}


def live_regime(label):
    return regime_vocab.evidence_regime({"regime": label, "confidence": "STRONG"}, "2026-10-06T04:00:00+00:00")


def test_t861_live_regime_label_from_evidence_regime(tmp_path):
    s = store(tmp_path)
    s.save_ideas([make("A", [ACT, T1], "ACTIVE"), make("B", [ACT, STOP], "CLOSED")])
    s.record_outcomes([outcome("A", "T1", live_regime("TRENDING_BULLISH")), outcome("B", "STOP", live_regime("TRENDING_BEARISH"))])
    report = so.build(s, DAY, load_costs(), now=NOW)
    rows = by_id(report)
    assert rows["A"]["regime_label"] == "TREND_UP" and rows["B"]["regime_label"] == "TREND_DOWN"   # old code: None
    assert rows["A"]["regime_confidence"] == "STRONG" and rows["A"]["regime_native"] == "TRENDING_BULLISH"
    assert "UNKNOWN" not in report["summary"]["comparisons"]["by_regime"]


def test_t861_unmapped_keeps_native_and_no_snapshot_is_unavailable(tmp_path):
    s = store(tmp_path)
    s.save_ideas([make("U", [ACT, T1], "ACTIVE"), make("N", [ACT, STOP], "CLOSED")])
    s.record_outcomes([outcome("U", "T1", live_regime("HIGH_VOLATILITY")), outcome("N", "STOP", None)])
    rows = by_id(so.build(s, DAY, load_costs(), now=NOW))
    assert rows["U"]["regime_label"] == "UNMAPPED" and rows["U"]["regime_native"] == "HIGH_VOLATILITY"
    assert rows["N"]["regime_label"] == "UNAVAILABLE"
    assert so.regime_label({"market_regime": "TREND_DOWN|NORMAL_VOL"}) == "TREND_DOWN"   # legacy block, same vocabulary


def pos(pid, opened, side="BUY", sym="X26OCT105CE", status="CLOSED"):
    return {"id": pid, "tradingsymbol": sym, "side": side, "status": status, "kind": "OPTION",
            "opened_at": at(opened).isoformat()}


def test_t861_personal_position_marks_taken_and_others_not_taken(tmp_path):
    s = store(tmp_path)
    took = make("TOOK", [ACT, T1], "ACTIVE")
    other = make("OTHER", [ACT, STOP], "CLOSED", contract=True)
    other.contract = {**other.contract, "tradingsymbol": "Y26OCT50PE"}
    s.save_ideas([took, other])
    report = so.build(s, DAY, load_costs(), now=NOW, positions=[pos("p1", "10:25")])
    rows = by_id(report)
    assert rows["TOOK"]["journal"]["taken"] is True and rows["TOOK"]["journal"]["personal_match"]["state"] == "MATCHED"
    assert rows["OTHER"]["journal"]["taken"] is False
    tvn = report["summary"]["comparisons"]["taken_vs_not"]
    assert tvn["status"] == "OK" and tvn["taken"]["n"] == 1 and tvn["not_taken"]["n"] == 1   # old code: UNAVAILABLE
    assert report["personal_match_basis"]["status"] == "OK"


def test_t861_ambiguous_wrong_side_and_early_fill_are_never_credited(tmp_path):
    ideas = [make("A", [ACT], "ACTIVE"), make("B", [ACT], "ACTIVE")]
    m = personal_match.match([{"idea_id": i.idea_id, "kind": "OPTION", "side": "BUY", "contract": i.contract,
                               "events": [{"type": "ACTIVATED", "at": at("10:20").isoformat()}]} for i in ideas],
                             [pos("p1", "10:25")], DAY)
    assert m["A"]["state"] == m["B"]["state"] == "UNLINKED"            # two ideas, one position: cannot tell which
    one = [{"idea_id": "A", "kind": "OPTION", "side": "BUY", "contract": {"tradingsymbol": "X26OCT105CE"},
            "events": [{"type": "IDEA", "at": at("10:20").isoformat()}]}]
    assert personal_match.match(one, [pos("p1", "10:10")], DAY)["A"]["state"] == "NONE"            # filled before the alert
    assert personal_match.match(one, [pos("p1", "10:25", side="SELL")], DAY)["A"]["state"] == "NONE"
    assert personal_match.match(one, [pos("p1", "10:25"), pos("p2", "10:30")], DAY)["A"]["state"] == "UNLINKED"
    assert personal_match.taken(False, {"state": "MATCHED"}) is False   # a recorded link always wins


def test_t861_other_session_never_matches_todays_positions(tmp_path):
    s = store(tmp_path)
    s.save_ideas([make("A", [ACT, T1], "ACTIVE")])
    later = NOW.replace(day=NOW.day + 1)
    report = so.build(s, DAY, load_costs(), now=later, positions=[pos("p1", "10:25")])
    assert by_id(report)["A"]["journal"]["taken"] is None
    assert report["personal_match_basis"]["status"] == "UNAVAILABLE"

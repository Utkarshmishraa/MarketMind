"""T-1503: the Desk "Four questions" said "Gain bigger than loss? Unknown: levels missing" while the card carried entry,
stop and targets. Root cause: plain_facts.q_gain_vs_loss worded its answer only from the risk gate's risk_reward check
or the row's reward_risk field; a row without them (the gate-error path skips the router's _attach_rr) got "Unknown".

Now the server measures it with the same reward_risk.measure on the card's own levels and the configured basis
(risk.yaml entry.rr_basis); "Unknown" only when a level is missing. Old code: the first test fails (GREY Unknown).
Every figure is SIMULATED; no Kite, no network, no orders."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

import yaml

from orchestrator import reward_risk
from orchestrator.ideas import plain_facts, risk_gate
from orchestrator.ideas.series import IST

NOW = datetime(2026, 10, 23, 10, 40, tzinfo=IST)
LIM = {"min_rr": 1.5, "rr_basis": "t2", "chase_pct": 10.0, "quote_age_s": 60.0, "min_bt_trades": 30.0,
       "min_bt_exp": 0.0}
CONFIG = Path(plain_facts.__file__).resolve().parents[2] / "config"


def _row(stop=21.0, targets=(36.24, 42.0)):
    """A desk row as the gate-error path leaves it: levels in the payload, no risk_gate checks, no reward_risk."""
    return {"event_id": "e-sim1503", "status": "PENDING_APPROVAL", "category": "OPTION_IDEA",
            "event_at": "2026-10-23T10:05:00+05:30",
            "payload": {"idea_id": "i-sim1503", "kind": "OPTION", "event_type": "IDEA", "price": 30.0,
                        "contract": {"tradingsymbol": "SIMX26NOV1400PE", "lot_size": 375},
                        "detail": {"stop": stop, "targets": list(targets)}},
            "risk_gate": {"verdict": "ERROR", "checks": []}}


def _gain(row, lim=LIM):
    return next(q for q in plain_facts.plain_block(row, lim, NOW)["questions"] if q["id"] == "gain_vs_loss")


def test_levels_without_reward_risk_are_measured_never_levels_missing():
    q = _gain(_row())
    # entry 30, stop 21, T2 42: 12 / 9 = 1.33 on the t2 basis, amber (1.0 up to the 1.5 minimum), rupees per 375 lot
    assert q["colour"] == "AMBER", q
    assert q["answer_text"] == "Risk Rs 3,375 to make Rs 4,500 (second target)"
    assert "Reward:risk 1.33 to the second target (T2)" in q["basis"] and "minimum 1.5" in q["basis"]
    t1 = _gain(_row(), {**LIM, "rr_basis": "t1"})                                     # 6.24 / 9 = 0.69: red
    assert t1["colour"] == "RED" and t1["answer_text"] == "No: risk Rs 3,375 to make Rs 2,340 (first target)"
    # the list form (desk rows) carries the same answer
    assert plain_facts.compact(plain_facts.plain_block(_row(), LIM, NOW))["q"][1] == \
        ["AMBER", "Risk Rs 3,375 to make Rs 4,500 (second target)"]


def test_the_fallback_is_the_gates_own_measure_on_the_same_basis():
    row = _row()
    subject = risk_gate.subject_from_item(row)
    gate = reward_risk.measure(subject["entry"], subject["stop"], subject["targets"], "t2", 1.5)
    assert f"Reward:risk {gate['value']:.2f} to the second target ({gate['used']})" in _gain(row)["basis"]


def test_a_null_stop_or_no_target_stays_unknown():
    q = _gain(_row(stop=None))
    assert q["colour"] == "GREY" and q["answer_text"] == "Unknown: levels missing"
    assert q["basis"] == "unknown: entry or stop missing on this card"
    q = _gain(_row(targets=()))
    assert q["colour"] == "GREY" and q["answer_text"] == "Unknown: levels missing"


def test_code_review_6_levels_on_the_wrong_side_are_unknown_never_green():
    """Code review 23 Oct #6: per_target uses distances only, so a long premium with its stop ABOVE the entry (30 vs 36:
    T2 42 is 12 / 6 = 2.0) or targets BELOW it (12: 18 / 9 = 2.0) answered "Yes" in green on a card no gate checked."""
    for row in (_row(stop=36.0), _row(targets=(20.0, 12.0))):
        q = _gain(row)
        assert q["colour"] == "GREY" and q["answer_text"] == "Unknown: levels inconsistent", q
        assert "wrong side of the entry 30 for a BUY" in q["basis"]
    assert _gain(_row(stop=30.0))["answer_text"] == "Unknown: levels inconsistent"      # stop at the entry: no risk


def test_the_gate_check_still_wins_when_it_ran():
    row = _row()
    row["risk_gate"]["checks"] = [{"name": "risk_reward", "status": "PASS", "value": 2.4, "limit": 1.5}]
    row["rr_used"] = "T2"
    assert _gain(row)["colour"] == "GREEN"


def test_basis_comes_from_risk_yaml():
    risk = yaml.safe_load((CONFIG / "risk.yaml").read_text(encoding="utf-8"))
    assert plain_facts.limits()["rr_basis"] == reward_risk.basis_of(risk["entry"])

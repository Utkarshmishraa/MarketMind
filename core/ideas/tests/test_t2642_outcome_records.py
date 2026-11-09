"""T-2642 (owner mandate Part 4.3 + 6): one outcome record per idea, its lifecycle state and its failure reasons.
SIMULATED fixtures, fixed clock (no Kite, no orders). Before T-2642 no record, no lifecycle state beyond the five
session-outcome labels and no failure classification existed (ideas.outcome_records missing)."""
from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from ideas import outcome_records as orc
from ideas import paper_ledger as pl
from ideas.ideas.series import IST
from ideas.tests.test_t236_session_outcomes import ACT, DAY, LEVELS, STOP, T1, WATCH, make, store
from option_charges import load_costs
from shared.contracts.provenance import record_label

AFTER_CLOSE = datetime.combine(DAY, datetime.strptime("16:30", "%H:%M").time(), IST)
CUTS = orc.load_cuts()


def session(tmp_path):
    s = store(tmp_path)
    s.save_ideas([
        make("WIN", [ACT, T1, ("TARGET_3_HIT", "11:30", 7.2, dict(final=True, targets_hit=3, return_pct=41.2))], "CLOSED"),
        make("LOSS", [ACT, STOP], "CLOSED", family="OTHER_FAM"),
        make("EXP", [ACT, ("TIME_EXIT", "15:15", 5.0, dict(return_pct=-2.0, reason="PLAN_EXIT"))], "CLOSED"),
        make("OPEN", [ACT], "ACTIVE"),
        make("NOENT", [WATCH], "PENDING"),
        make("FILT", [WATCH, ("IDEA_CANCELLED", "10:20", 5.1, dict(LEVELS, reason="LOSS_FILTER", why="NIFTY against"))],
             "CANCELLED"),
        make("INV", [WATCH, ("IDEA_CANCELLED", "10:25", 5.1, dict(LEVELS, reason="UNDERLYING_INVALIDATION", invalidation=99.0, underlying=98.5))],
             "CANCELLED"),
        make("NEVER", [WATCH, ("IDEA_EXPIRED", "14:00", 5.1,
                               dict(reason="entry level did not trade before the cut-off"))], "EXPIRED"),
    ])
    return s


def built(tmp_path, settled=AFTER_CLOSE):
    s = session(tmp_path)
    ledger = pl.PaperLedger(tmp_path / "ledger.sqlite3")
    pl.run(s, ledger, DAY, load_costs(), tape_roots=[])
    records = orc.build_session(s, ledger, DAY, load_costs(), CUTS, now=AFTER_CLOSE, settled=settled)
    return s, ledger, {r["idea_id"]: r for r in records}


def test_t2642_every_idea_gets_one_record_with_its_lifecycle_state(tmp_path):
    _, ledger, recs = built(tmp_path)
    assert set(recs) == {"WIN", "LOSS", "EXP", "OPEN", "NOENT", "FILT", "INV", "NEVER"}   # untriggered ones too
    assert recs["WIN"]["state"] == "TARGET_HIT"
    assert recs["LOSS"]["state"] == "STOP_HIT"
    assert recs["EXP"]["state"] == "TIME_EXIT"
    assert recs["OPEN"]["state"] == "PAPER_OPEN" and recs["OPEN"]["net_r"] is None   # never a result before the end
    assert recs["FILT"]["state"] == "FILTERED_OUT" and recs["FILT"]["filter_reason"] == "NIFTY against"
    assert recs["INV"]["state"] == "INVALIDATED_BEFORE_ENTRY"
    assert recs["NEVER"]["state"] == "NEVER_TRIGGERED"
    assert recs["NOENT"]["state"] == "NEVER_TRIGGERED"   # the session's bars are final: it never triggered
    assert recs["LOSS"]["path"][:1] == ["GENERATED"] and recs["LOSS"]["path"][-2:] == ["PAPER_OPEN", "STOP_HIT"]
    assert "TRIGGERED" in recs["LOSS"]["path"]
    # an idea that never traded is never a win or a loss and has no failure reason
    for idea_id in ("NOENT", "FILT", "INV", "NEVER"):
        assert recs[idea_id]["net_r"] is None and recs[idea_id]["failures"] == [] and recs[idea_id]["paper_status"] == "NONE"
    # the record carries the signal-time facts, copied from the stores
    loss = recs["LOSS"]
    assert loss["family"] == "OTHER_FAM" and loss["side"] == "BUY" and loss["kind"] == "OPTION"
    assert loss["timeframe_minutes"] == 5 and loss["rule_version"] and loss["signal_at"].startswith("2026-10-06T10:20")
    assert loss["entry"] == 5.1 and loss["stop"] == 4.2 and loss["targets"] == [6.0, 6.5, 7.2]
    assert loss["provenance"] == "MODELLED" and loss["entry_fill_basis"] == "FALLBACK"   # no quote: modelled premium
    assert loss["backtest"]["verdict"] == "N/A"   # option ideas are not gated (risk.yaml backtest_gate.applies_to)
    assert loss["net_r"] < -1.0 and loss["costs_rupees_1_lot"] > 0 and loss["paper_status"] == "CLOSED"
    assert loss["chart"]["symbol"] == "X" and loss["chart"]["entry_at"] and [s["type"] for s in loss["stages"]] == \
        ["ACTIVATED", "STOP_HIT"]


def test_t2642_an_unfinished_session_keeps_the_last_stage_and_records_are_idempotent(tmp_path):
    _, ledger, recs = built(tmp_path, settled=False)   # bars not final (or calendar unknown): nothing is complete
    assert recs["NOENT"]["state"] == "WATCH_ONLY" and recs["NOENT"]["horizon_complete"] is False
    orc.write_session(ledger, DAY.isoformat(), list(recs.values()))
    first = {r["idea_id"]: r for r in orc.read_records(ledger)}
    orc.write_session(ledger, DAY.isoformat(), list(recs.values()))
    again = {r["idea_id"]: r for r in orc.read_records(ledger)}
    assert again == first and len(again) == 8
    assert again["LOSS"]["confirmations"] == recs["LOSS"]["confirmations"] and again["LOSS"]["path"] == recs["LOSS"]["path"]


def _event(kind, hm, event_id=None, **detail):
    return {"event_id": event_id or f"{kind}-{hm}", "type": kind, "at": f"2026-10-06T{hm}:00+05:30", "detail": detail}


def test_t2642_missed_filtered_ready_watch_and_managed_states():
    idea = {"status": "CLOSED", "horizon": "OPTION"}
    act = _event("ACTIVATED", "10:20", "A1")
    row = {"outcome": "STOP_FIRST", "exit_type": "STOP_HIT", "levels_valid": True, "exit_reason": "stop"}
    # an entry the owner saw too late: the paper result is kept, the state says missed (late)
    state, path = orc.lifecycle(idea, [act, _event("STOP_HIT", "10:40")], row, {"net_r": -1.1},
                                {"A1": {"shown": False, "reason": "missed_entry"}}, {}, True)
    assert state == "MISSED_LATE" and path[-2:] == ["STOP_HIT", "MISSED_LATE"]
    # an untriggered idea kept out of the inbox by a notification rule is filtered out
    card = _event("IDEA", "10:10", "I1")
    state, _ = orc.lifecycle({"status": "EXPIRED"}, [card], {"outcome": "NOT_ENTERED"}, None,
                             {"I1": {"shown": False, "reason": "duplicate_option"}}, {}, True)
    assert state == "FILTERED_OUT"
    # a card routed to the owner is ready for review until the session ends
    state, _ = orc.lifecycle({"status": "PENDING", "horizon": "OPTION"}, [card], {"outcome": "NOT_ENTERED"}, None, {},
                             {"I1": {"status": "PENDING_APPROVAL"}}, False)
    assert state == "READY_FOR_REVIEW"
    held = _event("IDEA", "10:10", "I2", market_now={"alignment": "AGAINST", "held": True, "label": "Against the market"})
    state, _ = orc.lifecycle({"status": "PENDING"}, [held], {"outcome": "NOT_ENTERED"}, None, {}, {}, False)
    assert state == "WATCH_ONLY"
    approaching = _event("APPROACHING", "10:05")
    assert orc.lifecycle({"status": "PENDING"}, [approaching], {"outcome": "NOT_ENTERED"}, None, {}, {}, False)[0] \
        == "APPROACHING"
    assert orc.lifecycle({"status": "PENDING"}, [], {"outcome": "NOT_ENTERED"}, None, {}, {}, False)[0] == "GENERATED"
    # trailed stops after T1 are managed exits, by the sign of the paper result after costs
    trail = {"outcome": "T1_BEFORE_STOP", "exit_type": "TRAILING_STOP_HIT", "levels_valid": True}
    assert orc.lifecycle(idea, [act], trail, {"net_r": 0.4}, {}, {}, True)[0] == "MANAGED_PROFIT_EXIT"
    assert orc.lifecycle(idea, [act], trail, {"net_r": -0.05}, {}, {}, True)[0] == "MANAGED_LOSS_EXIT"
    # an underlying-invalidation exit is a managed exit, not the planned stop
    inval = {"outcome": "STOP_FIRST", "exit_type": "STOP_HIT", "levels_valid": True,
             "exit_reason": "underlying invalidation exit"}
    assert orc.lifecycle(idea, [act], inval, {"net_r": -0.6}, {}, {}, True)[0] == "MANAGED_LOSS_EXIT"
    # incoherent levels or an idea no pass could follow are unscorable, never a result
    assert orc.lifecycle(idea, [act], {**row, "levels_valid": False}, None, {}, {}, True)[0] == "UNSCORABLE_DATA"
    ended = {"outcome": "EXPIRED", "exit_type": None, "levels_valid": True}
    assert orc.lifecycle(idea, [act, _event("TRACKING_ENDED", "12:00")], ended, None, {}, {}, True)[0] == "UNSCORABLE_DATA"


def test_t2642_states_are_exactly_the_mandate_list():
    assert list(orc.STATES) == ["GENERATED", "FILTERED_OUT", "WATCH_ONLY", "APPROACHING", "TRIGGERED",
                                "READY_FOR_REVIEW", "PAPER_OPEN", "TARGET_HIT", "STOP_HIT", "MANAGED_PROFIT_EXIT",
                                "MANAGED_LOSS_EXIT", "TIME_EXIT", "NEVER_TRIGGERED", "INVALIDATED_BEFORE_ENTRY",
                                "MISSED_LATE", "EXPIRED", "UNSCORABLE_DATA"]
    assert set(orc.RULES) == set(orc.FAILURES)   # every failure code has exactly one rule


def rec(**over):
    base = {"state": "STOP_HIT", "path": ["GENERATED", "TRIGGERED", "PAPER_OPEN", "STOP_HIT"], "kind": "OPTION",
            "side": "BUY", "net_r": -1.1, "mfe_r": 0.2, "minutes_to_outcome": 12, "entry": 100.0,
            "reward_risk_t1": 1.5, "regime_label": "TREND_UP", "quote": None, "confirmations": {}, "facts": {}}
    return {**base, **over}


@pytest.mark.parametrize("over, code", [
    ({}, "FALSE_BREAKOUT"),
    ({"mfe_r": 0.05}, "MARKET_MOVED_AGAINST"),
    ({"state": "TIME_EXIT", "mfe_r": 0.3, "minutes_to_outcome": 200}, "NO_FOLLOW_THROUGH"),
    ({"state": "TIME_EXIT", "mfe_r": 0.3, "minutes_to_outcome": 200}, "THETA_DECAY"),
    ({"facts": {"cross_to_activated_min": 45}}, "ENTRY_TOO_LATE"),
    ({"regime_label": "RANGE"}, "CHOPPY_RANGE"),
    ({"reward_risk_t1": 0.8}, "POOR_REWARD_RISK"),
    ({"facts": {"entry_fill": 104.0}}, "PREMIUM_TOO_HIGH"),
    ({"facts": {"iv_change_pct": -15.0}}, "IV_CRUSH"),
    ({"quote": {"spread_pct": 3.5}}, "WIDE_SPREAD"),
    ({"quote": {"verdict": "THIN"}}, "POOR_LIQUIDITY"),
    ({"quote": {"quote_age_s": 120}}, "STALE_QUOTE"),
    ({"facts": {"r_beyond_stop": 0.3}}, "SLIPPAGE"),
    ({"mfe_r": 0.8, "minutes_to_outcome": 90}, "STOP_BEFORE_TARGET"),
    ({"confirmations": {"market_now": {"passed": False}}}, "WRONG_REGIME"),
    ({"state": "UNSCORABLE_DATA", "net_r": None}, "DATA_GAP"),
    ({"state": "MISSED_LATE"}, "MISSED_DELAYED"),
])
def test_t2642_each_failure_rule_fires_on_its_stored_fact(over, code):
    assert code in orc.failure_reasons(rec(**over), CUTS)


def test_t2642_failure_rules_need_their_fact_and_allow_several_reasons():
    clean = rec(mfe_r=0.8, minutes_to_outcome=90, state="TIME_EXIT", net_r=-0.2)
    reasons = orc.failure_reasons(clean, CUTS)
    assert "FALSE_BREAKOUT" not in reasons and "IV_CRUSH" not in reasons and "WIDE_SPREAD" not in reasons
    several = orc.failure_reasons(rec(regime_label="RANGE", reward_risk_t1=0.8, quote={"spread_pct": 4.0}), CUTS)
    assert {"FALSE_BREAKOUT", "CHOPPY_RANGE", "POOR_REWARD_RISK", "WIDE_SPREAD"} <= set(several)
    # a winner has no loss reasons; an untriggered idea has none at all
    assert orc.failure_reasons(rec(state="TARGET_HIT", net_r=1.5, regime_label="RANGE"), CUTS) == []
    assert orc.failure_reasons(rec(state="NEVER_TRIGGERED", net_r=None), CUTS) == []
    assert orc.failure_reasons(rec(state="FILTERED_OUT", net_r=None), CUTS) == []


def test_t2642_provenance_labels():
    assert record_label({"provenance": "REPLAY", "kind": "OPTION"}, None, None) == "REPLAY"
    assert record_label({"provenance": "SIMULATED", "kind": "OPTION"}, None, None) == "TEST"
    assert record_label({"provenance": "LIVE", "kind": "EQUITY"}, None, None) == "EQUITY"
    assert record_label({"provenance": "LIVE", "kind": "OPTION"}, {"entry_fill_basis": "TAPE"}, None) == "REAL_OPTION"
    assert record_label({"provenance": "LIVE", "kind": "OPTION"}, {"entry_fill_basis": "FALLBACK"}, None) == "MODELLED"
    assert record_label({"provenance": "LIVE", "kind": "OPTION"}, None, {"bid": 5.0, "ask": 5.2}) == "REAL_OPTION"


def test_t2642_job_writes_records_and_summaries(tmp_path, monkeypatch):
    s = session(tmp_path)
    monkeypatch.setenv("BATCH_RESULT_FILE", str(tmp_path / "result.json"))
    monkeypatch.delenv("MIA_QUOTE_TAPE_DIR", raising=False)
    monkeypatch.setattr(orc, "settled_now", lambda now: AFTER_CLOSE + timedelta(minutes=1))
    from ideas import performance
    monkeypatch.setattr(performance, "backtest_families", lambda source=None: {"status": "UNAVAILABLE", "families": [],
                                                                              "reason": "test"})
    assert pl.main(["--session", DAY.isoformat(), "--db", str(s.database_path)]) == 0
    assert orc.main(["--session", DAY.isoformat(), "--db", str(s.database_path)]) == 0
    ledger = pl.PaperLedger(pl.ledger_path(s.database_path))
    assert len(orc.read_records(ledger)) == 8
    daily = performance.summary_view(ledger, "daily")
    assert daily["status"] == "OK" and daily["period"] == DAY.isoformat()
    assert daily["counts_by_stage"]["STOP_HIT"] == 1 and daily["counts_by_stage"]["FILTERED_OUT"] == 1
    assert orc.main(["--session", DAY.isoformat(), "--db", str(s.database_path)]) == 0   # rerun: same rows
    assert len(orc.read_records(ledger)) == 8
    assert orc.main(["--session", DAY.isoformat(), "--db", str(tmp_path / "absent.sqlite3")]) == orc.EXIT_CONFIG_ERROR

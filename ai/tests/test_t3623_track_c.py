"""T-3623 round 3 Track C (owner 15 Nov 2026 night): the live alerts' market-data lessons. Old code had no Track C: no
holdout cut before parsing, no unknown-not-zero facts, no date split with an embargo and a purge, no one-label check."""
from __future__ import annotations

import json

from aiad.intelligence import alert_lessons, overnight_report, round3_metrics


def alert(session, label=1, closed=None, pcr=0.8, change="UNKNOWN", own="UNKNOWN", key=None):
    return {"key": key or f"k-{session}-{label}-{pcr}", "session": session, "at": f"{session}T10:15:00+05:30", "label": label,
            "outcome": {"label": label, "closed_at": f"{closed or session}T14:00:00+05:30"},
            "facts": {"family": "STAGED_BREAKOUT", "side": "CE", "symbol": "TCS", "is_index": False, "direction": 1,
                      "market_chain": {"status": "OK", "pcr": pcr, "pcr_change": change, "atm_iv": 12.5},
                      "own_chain": {"status": own}, "news": {"status": "UNKNOWN"}, "similar": {"status": "UNKNOWN"}}}


def test_holdout_lines_are_never_parsed():
    lines = [json.dumps(alert("2026-11-05")), '{"session": "2026-11-06", not parsed', '{"session":"2026-11-13", "x": ']
    assert [a["session"] for a in alert_lessons.development(lines)] == ["2026-11-05"]


def test_unknown_is_written_unknown_never_zero():
    f = alert_lessons.facts_of(alert("2026-10-20", change="UNKNOWN"), 0.49)
    assert f["nifty_chain"]["pcr"] == 0.8 and f["nifty_chain"]["pcr_change"] == "unknown"
    assert f["own_chain"] == "unknown" and f["news"] == "unknown" and f["similar_alerts"] == "unknown"
    assert 0 not in f["nifty_chain"].values()


def test_split_embargoes_and_purges_alerts_whose_outcome_reaches_practice():
    alerts = [alert("2026-10-20"), alert("2026-10-28", closed="2026-10-30"), alert("2026-10-29"), alert("2026-11-02")]
    parts = alert_lessons.split(alerts)
    assert [a["session"] for a in parts["train"]] == ["2026-10-20"]   # 28 Oct purged (closed in practice), 29 Oct embargo
    assert [a["session"] for a in parts["practice"]] == ["2026-11-02"]


def _cand(run, lr, r, brier, bal=0.6, seed=3623):
    card = {"brier": brier, "balanced_accuracy": bal, "hold_recall": 0.5, "fail_recall": 0.6}
    return {"run": run, "settings": {"lr": lr, "r": r, "seed": seed}, "best_step": 100,
            "best_key": list(round3_metrics.rank_key({"overall": {"model": card}})),
            "checkpoints": [{"step": 100, "panel": {"overall": {"model": card}}}]}


def test_configuration_pick_ties_go_to_the_lower_lr_then_the_smaller_rank():
    cands = {"B2-runA": _cand("A", 2e-4, 16, 0.2401), "B2-runB": _cand("B", 1e-4, 16, 0.2404), "B2-runD": _cand("D", 1e-4, 8, 0.2402)}
    assert overnight_report.pick_config(cands) == "B2-runD"   # equal to 0.001: lower lr, then rank 8
    assert overnight_report.pick_config({**cands, "B2-runC": _cand("C", 5e-5, 16, 0.230)}) == "B2-runC"


def test_seeds_keep_the_median_never_the_best_and_report_the_spread():
    runs = [_cand("s1", 1e-4, 16, 0.22, seed=1), _cand("s2", 1e-4, 16, 0.25, seed=2), _cand("s3", 1e-4, 16, 0.23, seed=3)]
    s = overnight_report.seed_comparison(runs)
    assert s["kept"]["run"] == "s3" and s["brier"]["worst"] == 0.25 and s["brier"]["mean"] == round((0.22 + 0.25 + 0.23) / 3, 4)


def test_calibration_is_fitted_on_the_panel_and_reported_with_the_spread():
    ps = [0.9] * 30 + [0.8] * 30 + [0.3] * 20
    ys = [True] * 12 + [False] * 18 + [True] * 10 + [False] * 20 + [False] * 20
    cal = overnight_report.calibration(ps, ys)
    assert cal["raw_said_hold_share"] == 0.75 and sum(cal["raw_spread_10_bins"]) == 80
    assert cal["panel_calibrated"]["brier"] < cal["panel_raw"]["brier"]   # an over-confident HOLD is pulled down
    assert 0.1 <= cal["threshold"] <= 0.9
    assert overnight_report.apply_calibration(cal, 0.9) < 0.9


def test_target_is_one_letter_of_the_one_label():
    row = alert_lessons.row_of(alert("2026-10-20", label=0), 0.49, True)
    assert row["messages"][1]["content"].startswith("F\n") and row["positive"] is False
    assert "0.8" in row["messages"][0]["content"] and "unknown" in row["messages"][0]["content"]

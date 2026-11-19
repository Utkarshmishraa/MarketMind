"""Owner 4 Nov 2026: Backtest > Tuning's "Tuning so far" (ideas/tuning_progress.py) and the committed study results
(backtest/study_results.py). Fixed data: stored research-loop nights, versioned decisions, and the committed 3-4 Nov study
reports scored with their pre-registered bars. Fails on the old code: the research-loop view had no tuning block, and no
reader of the committed study results existed (the owner saw no tuning progress)."""
from __future__ import annotations

import json
from pathlib import Path

from backtest import study_results as sr
from ideas import tuning_progress as tp


def _night(session, attempts_all, best_folds, state="DONE", candidates=0):
    return {"session": session, "candidates": [{}] * candidates,
            "search": {"families": [{"family": "STAGED_BREAKOUT", "side": "CE", "state": state, "attempts": 40,
                                     "attempts_all_nights": attempts_all, "trial_budget": 500, "candidates": candidates,
                                     "baseline": {"objective_r": -0.03},
                                     "best": {"changed": {"t1_r": 2.0}, "objective_r": 0.02, "positive_share": 0.86,
                                              "worst_fold": -0.02, "fold_r": best_folds, "status": "NOT_PROVEN"}}]}}


def test_nights_trials_best_folds_and_nothing_applied():
    bodies = [_night("2026-11-05", 80, {"f0": 0.04, "f1": -0.02, "f2": 0.01}, candidates=1),
              _night("2026-11-04", 40, {"f0": 0.01})]   # newest first, as read_bodies returns them
    out = tp.summary(bodies, {}, {}, [])
    assert out["nights"] == {"count": 2, "first": "2026-11-04", "last": "2026-11-05", "candidates_found": 1}
    fam = out["families"][0]
    assert (fam["nights_searched"], fam["trials"], fam["last_session"]) == (2, 80, "2026-11-05")
    assert (fam["best"]["folds"], fam["best"]["folds_positive"]) == (3, 2)
    assert out["applied_to_live_cards"] == 0
    assert out["live_cards"] == "Nothing has been approved and nothing has been applied to live cards yet."


def test_a_family_that_fails_before_its_first_night_says_why():
    """T-3898 (17 Nov 2026): INTRADAY_44EMA_PULLBACK CE / PE read last_state FAILED with 0 nights searched and no
    reason. Old code kept only the state of a night that did not search."""
    crash = "AttributeError: 'types.SimpleNamespace' object has no attribute 'expiry_at'"
    failed = {"session": "2026-11-16", "candidates": [], "search": {"families": [
        {"family": "INTRADAY_44EMA_PULLBACK", "side": "CE", "state": "FAILED", "reason": crash},
        {"family": "TRIAL_NIFTY_ORB60", "side": "PE", "state": "NO_TRADES", "reason": "no development trade of this family and side"},
        {"family": "OLD_ROW", "side": "CE", "state": "FAILED"}]}}
    fams = {(f["family"], f["side"]): f for f in tp.summary([failed], {}, {}, [])["families"]}
    ema = fams[("INTRADAY_44EMA_PULLBACK", "CE")]
    assert (ema["last_state"], ema["last_reason"], ema["last_tried"]) == ("FAILED", crash, "2026-11-16")
    assert (ema["nights_searched"], ema["last_session"], ema["best"]) == (0, None, None)
    assert fams[("TRIAL_NIFTY_ORB60", "PE")]["last_reason"] == "no development trade of this family and side"
    assert fams[("OLD_ROW", "CE")]["last_reason"] == "no reason was recorded"       # never a bare FAILED
    searched = _night("2026-11-17", 40, {"f0": 0.01})
    searched["search"]["families"][0].update(family="INTRADAY_44EMA_PULLBACK")
    later = {(f["family"], f["side"]): f for f in tp.summary([searched, failed], {}, {}, [])["families"]}
    ema = later[("INTRADAY_44EMA_PULLBACK", "CE")]
    assert (ema["last_state"], ema["last_reason"], ema["last_tried"], ema["nights_searched"]) == ("DONE", None, "2026-11-17", 1)
    back = {(f["family"], f["side"]): f for f in tp.summary([{**failed, "session": "2026-11-18"}, searched], {}, {}, [])["families"]}
    ema = back[("INTRADAY_44EMA_PULLBACK", "CE")]                                    # it searched once, then crashed
    assert (ema["last_state"], ema["last_reason"], ema["last_session"], ema["nights_searched"]) == ("FAILED", crash, "2026-11-17", 1)


def test_approved_rejected_rolled_back_are_counted_and_live_cards_still_untouched():
    cfgs = {("STAGED_BREAKOUT", "CE"): {"version": 3, "action": "APPROVED", "history": [
        {"action": "APPROVED"}, {"action": "ROLLED_BACK"}, {"action": "APPROVED"}]}}
    out = tp.summary([], cfgs, {"a" * 16: {"decision": "REJECTED"}}, [])
    assert {k: out["decisions"][k] for k in ("approved", "rejected", "rolled_back")} == {"approved": 2, "rejected": 1, "rolled_back": 1}
    assert out["applied_to_live_cards"] == 0 and "nothing has been applied to live cards yet" in out["live_cards"]


def test_committed_studies_are_scored_from_their_raw_reports():
    studies = {s["id"]: s for s in sr.read_all()}
    staged = studies["2026-11-04-staged-targets"]
    assert staged["holdout_scored"] is True
    assert {(f["family"], f["verdict"]) for f in staged["families"]} == {("STAGED_BREAKOUT", "NOT PROVEN"), ("STAGED_BREAKDOWN", "NOT PROVEN")}
    ema = studies["2026-11-04-ema-cross"]
    assert (ema["variants"], ema["supported"], ema["verdict"]) == (64, 0, "NOT PROVEN")
    assert sum(ema["pairs_20_vs_21"].values()) == 32
    search = studies["2026-11-03-staged-search"]
    assert search["trials"] == 240 and all(f["best"]["folds"] == 7 for f in search["families"])
    assert [s["ran"] for s in sr.read_all()] == sorted((s["ran"] for s in sr.read_all()), reverse=True)


def test_the_bars_follow_the_preregistration(tmp_path: Path):
    good = {"label": "PRIMARY: x", "holdout": {"mean_r_session": 0.1, "mean_r_trade": 0.05, "session_t": {"t": 2.1}, "n": 400},
            "development": {"mean_r_session": 0.1}, "folds": {"positive_share_sessions": 0.6, "dsr": {"dsr": 0.96}}}
    assert sr.staged_rule_set(good)["verdict"] == sr.SUPPORTED
    assert sr.staged_rule_set({**good, "holdout": {**good["holdout"], "session_t": {"t": 1.9}}})["verdict"] == sr.NOT_PROVEN
    v = {"selection": {"mean_net_r": 0.1}, "oos": {"mean_net_r": 0.2, "mean_net_r_ci95": [0.01, 0.3]}, "positive_years": 0.5}
    assert sr.ema_variant(v) == sr.SUPPORTED
    assert sr.ema_variant({**v, "oos": {"mean_net_r": 0.2, "mean_net_r_ci95": [-0.01, 0.3]}}) == sr.NOT_PROVEN
    (tmp_path / "x").mkdir()
    (tmp_path / "x" / "study.json").write_text(json.dumps({"kind": "unknown"}), encoding="utf-8")
    assert sr.read_all(tmp_path) == [] and sr.read_all(tmp_path / "missing") == []

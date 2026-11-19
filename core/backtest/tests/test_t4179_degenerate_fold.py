"""T-4179: a walk-forward fold whose mean net R is beyond any real result (a broken trade in it) is named and left out of
every average, instead of dragging the search's mean_oos_r to minus 2.67 trillion (the PE 44 EMA search, 18 Nov)."""
import pytest

from backtest.tools import param_search as ps
from backtest.tests.test_t1154_param_search import VALIDATION, item, meta_of, run, sessions, trade


def _evaluate(bad_fold):
    def fake(its, v, *a):
        f1 = [40, -1.0e13 if bad_fold else 4.0]   # one fold of 40 trades whose R sum is absurd
        return {"blocks": {"warmup": [50, 5.0], "f0": [40, 2.0], "f1": f1, "f2": [40, -1.0]},
                "unlabelled": 0, "moments": {"n": 60, "mean": 0.02, "sd": 0.5, "skew": 0.0, "kurt": 3.0}}
    return fake


def test_score_names_a_degenerate_fold_and_leaves_it_out_of_the_objective():
    result = {"blocks": {"f0": [40, 2.0], "f1": [40, -1.0e13], "f2": [40, -1.0]}}
    s = ps.score(result, ["f0", "f1", "f2"], 100, 30)
    assert s["degenerate_folds"] == {"f1": round(-1.0e13 / 40, 4)}
    assert s["fold_r"]["f1"] is None
    assert s["objective"] == round((0.05 - 0.025) / 2, 4)   # the two sound folds only
    assert s["worst_fold"] == -0.025


def test_walk_forward_mean_excludes_the_degenerate_fold_and_names_it(tmp_path, monkeypatch):
    days = sessions(40)
    items = [item(trade(s)) for s in days]
    monkeypatch.setattr(ps, "evaluate", _evaluate(True))
    run(items, meta_of(days), tmp_path, max_trials=3)
    rep = ps.report(tmp_path, "STAGED_BREAKDOWN", "PE", min_trades=40, min_fold_trades=30, validation=VALIDATION)
    wf = rep["walk_forward_selection"]
    assert wf["mean_oos_r"] == round((0.05 - 0.025) / 2, 4)
    assert wf["baseline_mean_oos_r"] == wf["mean_oos_r"]
    names = {(d["fold"], d["of"]) for d in wf["degenerate_folds"]}
    assert names == {("f1", "the chosen variant"), ("f1", "the rule in force")}
    assert all("left out" in d["reason"] and abs(d["mean_r"]) > ps.MAX_FOLD_ABS_R for d in wf["degenerate_folds"])


def test_a_sound_search_reports_no_degenerate_fold(tmp_path, monkeypatch):
    days = sessions(40)
    items = [item(trade(s)) for s in days]
    monkeypatch.setattr(ps, "evaluate", _evaluate(False))
    run(items, meta_of(days), tmp_path, max_trials=3)
    rep = ps.report(tmp_path, "STAGED_BREAKDOWN", "PE", min_trades=40, min_fold_trades=30, validation=VALIDATION)
    assert rep["walk_forward_selection"]["degenerate_folds"] == []
    assert rep["walk_forward_selection"]["mean_oos_r"] == round((0.05 + 0.1 - 0.025) / 3, 4)

"""T-4333 (owner 21 Nov 2026: "show it on the Research page 'What works so far'"): the edge search's one summary.

Pins: a row is grouped by its own stored figures and its real-price record only (proven, small edge, tuned and surviving, positive on model prices and on
real ones, gone on real ones, too few real trades to read, no edge); fewer than 30 real trades is never "gone"; a loss, a chance result, an edge smaller than
costs or a contradicted forward record is "no edge"; the counts add up to the list; ``read`` returns nothing for a missing or foreign file (the card then says the
search has not finished); the works payload carries the summary key.
"""
from __future__ import annotations

import json

from backtest.research import edge_search as es


def _e(key, tiers, conclusion="waiting for more results"):
    return {"key": key, "name": key, "tiers": tiers, "conclusion": conclusion, "why": "w", "development": {"n": 100}}


def _real(n, mean):
    return {"priced": n, "signals_on_recorded_sessions": n + 3, "summary": {"n": n, "readable": n >= 30, "win_pct": 50.0, "net_per_lot": {"mean": mean, "lo": mean - 100, "hi": mean + 100}}}


def test_a_row_is_grouped_by_its_own_figures_and_its_real_price_record_only():
    assert es.group_of(_e("a", ["PROVEN"]), None) == "PROVEN"
    assert es.group_of(_e("b", ["SMALL_EDGE", "CORRECTED"]), _real(2, -50.0)) == "SMALL_EDGE", "a graded line keeps its grade; its real record is shown beside it"
    assert es.group_of(_e("c", ["DEV_POSITIVE"]), None, {"survived_real": True}) == "TUNED_SURVIVED"
    assert es.group_of(_e("d", ["DEV_POSITIVE"]), _real(40, 120.0)) == "REAL_POSITIVE"
    assert es.group_of(_e("e", ["DEV_POSITIVE"]), _real(40, -120.0)) == "MODEL_ONLY"
    assert es.group_of(_e("f", ["DEV_POSITIVE"]), _real(12, -120.0)) == "NOT_READABLE", "fewer than 30 real trades is never 'gone'"
    assert es.group_of(_e("g", ["DEV_POSITIVE"]), None) == "NOT_READABLE"
    for word in ("rejected", "within chance", "edge smaller than costs", "forward record contradicts development", "no record yet"):
        assert es.group_of(_e("h", ["LIVE"], word), _real(40, 100.0)) == "NO_EDGE", word


def test_compose_counts_add_up_and_keep_the_owners_order(tmp_path):
    qlist = {"entries": [_e("a", ["SMALL_EDGE", "CORRECTED"]), _e("b", ["DEV_POSITIVE"]), _e("c", ["LIVE"], "rejected")]}
    final = {"recorded_sessions": {"first": "2026-10-15", "last": "2026-11-19", "count": 26}, "label": "x", "my_strategies": {"a": _real(4, 1250.0)}}
    out = es.compose(qlist, final, extras={"as_of": "23 Nov 2026", "forward": ["x"]})
    assert [g["code"] for g in out["groups"]] == list(es.CODES) and out["counts"]["on_the_list"] == 3
    assert sum(out["counts"][c] for c in es.CODES) == 3
    assert out["counts"]["SMALL_EDGE"] == 1 and out["counts"]["NOT_READABLE"] == 1 and out["counts"]["NO_EDGE"] == 1 and out["counts"]["PROVEN"] == 0
    assert out["forward"] == ["x"] and out["as_of"] == "23 Nov 2026" and out["schema"] == es.SCHEMA
    p = tmp_path / "s.json"
    p.write_text(json.dumps(out), encoding="utf-8")
    assert es.read(p)["counts"] == out["counts"]


def test_read_returns_nothing_for_a_missing_or_foreign_file(tmp_path):
    assert es.read(tmp_path / "none.json") is None
    (tmp_path / "x.json").write_text(json.dumps({"schema": "other/1"}), encoding="utf-8")
    assert es.read(tmp_path / "x.json") is None


def test_the_works_payload_carries_the_summary_key():
    from backtest.research import works_list
    import inspect
    assert "edge_search" in inspect.getsource(works_list.build)

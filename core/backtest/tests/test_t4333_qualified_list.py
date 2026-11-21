"""T-4333 (owner 21 Nov 2026): the qualified list, frozen before the one final run on real recorded prices.

Pins: a row is on the list by exactly the stated rules (PROVEN, SMALL EDGE, the whole-search correction, a development t of 2 with BOTH windows positive, a
live idea type, the owner's named rows) and a line whose windows are not stored is listed apart, never counted as positive in both; a late-day re-run's
grade replaces the stored one; every owner row is studied to one of the conclusion words; the counts are exact and say rows and rules apart; the
committed pre-registration is internally consistent (its counts equal its entries, the late-day line is the one SMALL EDGE and CORRECTED line, no line is
PROVEN, the three tuned MY rows say their later window lies inside development).
"""
from __future__ import annotations

import json

from backtest.tools import qualified_list as ql
from backtest.research import works_list  # noqa: F401 - the payload's producer

PREREG = ql.Path(__file__).resolve().parent.parent / "studies" / "t4333_qualified_list_preregistration.json"


def _rule(key, mean, t, first, later, grade="NO EDGE", corr="NOT_RUN", conf=("NONE", 0, None), cost=0.02, n=300):
    return {"key": key, "kind": "RULE_LINE", "name": key, "grade": grade, "neighbours_positive": "0/0",
            "development": {"n": n, "mean_net_pct": mean, "t": t, "t_cluster": None, "cost_pct": cost, "net_positive": mean > 0,
                            "selection_window": None if first is None else {"mean": first}, "later_window": None if later is None else {"mean": later}},
            "correction": {"state": corr}, "confirmation": {"state": conf[0], "n": conf[1], "mean_net_pct": conf[2]}}


def _live(key, t, n=100, conf=("NONE", 0, None)):
    return {"key": key, "kind": "LIVE_FAMILY", "name": key, "grade": None,
            "development": {"n": n, "mean_net_rupees": 50.0 if t > 0 else -50.0, "t": t, "net_positive": t > 0},
            "correction": {"state": "NOT_RUN"}, "confirmation": {"state": conf[0], "n": conf[1], "mean_net_pct": conf[2]}}


def test_a_row_is_on_the_list_by_the_stated_rules_only():
    rows = [_rule("A|signal", 0.2, 3.0, 0.1, 0.1), _rule("B|signal", 0.2, 3.0, 0.1, -0.1), _rule("C|signal", 0.2, 1.9, 0.1, 0.1),
            _rule("D|signal", 0.2, 3.0, None, None), _rule("E|signal", -0.1, 3.0, 0.1, 0.1), _rule("F|signal", 0.2, 3.0, 0.1, 0.1, grade="SMALL EDGE")]
    got = {r["key"]: ql.tiers_of(r) for r in rows}
    assert got["A|signal"] == ["DEV_POSITIVE"]
    assert got["B|signal"] == [], "positive in only one window: not on the list"
    assert got["C|signal"] == [], "t below 2: within chance"
    assert got["D|signal"] == ["DEV_POSITIVE_WINDOWS_NOT_STORED"], "windows not stored: listed apart, never counted as both positive"
    assert got["E|signal"] == [], "a loss after costs"
    assert got["F|signal"] == ["SMALL_EDGE", "DEV_POSITIVE"]
    assert ql.tiers_of(_rule("G|signal", 0.2, 1.0, 0.1, 0.1), graded="SMALL EDGE") == ["SMALL_EDGE"], "a re-run's grade replaces the stored one"
    assert ql.tiers_of(_rule("H|signal", 0.2, 1.0, 0.1, 0.1, corr="PASSES")) == ["CORRECTED"]
    assert ql.tiers_of(_live("TRIAL_X|PE|MODELLED", 1.0)) == ["LIVE"]
    assert ql.tiers_of(_rule("I|signal", 0.2, 1.0, 0.1, 0.1, grade="PROVEN")) == ["PROVEN"]


def test_every_row_is_studied_to_a_conclusion_in_the_order_of_strength_against_it():
    assert ql.conclude(_rule("a", -0.1, 3.0, 0.1, 0.1))["conclusion"] == "rejected"
    assert ql.conclude(_rule("a", 0.007, 3.0, 0.1, 0.1, cost=0.02))["conclusion"] == "edge smaller than costs"
    assert ql.conclude(_rule("a", 0.2, 3.0, 0.1, 0.1, conf=("NEGATIVE", 40, -0.1)))["conclusion"] == "forward record contradicts development"
    assert ql.conclude(_rule("a", 0.2, 1.2, 0.1, 0.1))["conclusion"] == "within chance"
    ok = ql.conclude(_rule("a", 0.2, 3.0, 0.1, 0.1, corr="PASSES", conf=("POSITIVE", 40, 0.1)))
    assert ok["conclusion"] == "confirmed on later data"
    wait = ql.conclude(_rule("a", 0.2, 3.0, 0.1, 0.1, conf=("WAITING", 7, 0.3)))
    assert wait["conclusion"] == "waiting for more results" and "23 more" in wait["why"]
    assert ql.conclude(_live("L", 1.0, n=0))["conclusion"] == "no record yet"
    assert {ql.conclude(r)["conclusion"] for r in (_rule("a", 0.2, 3.0, 0.1, 0.1), _live("L", -2.0))} <= set(ql.CONCLUSIONS)


def test_the_owner_rows_are_named_found_and_counted_apart_from_rules():
    works = {"rows": [_rule("MY_STRONG_RUNNING_TREND|signal", 0.13, 4.2, 0.09, 0.09), _rule("OSC_RSI_30_70_STOCKS|day|short|RANGE", 0.0, 0.2, 0.0, 0.0),
                      _rule("OSC_RSI_30_70_STOCKS|day|long|RANGE", 0.01, 1.1, 0.0, 0.0), _live("TRIAL_NIFTY_ORB60|PE|MODELLED", 3.3)]}
    out = ql.build(works, source_sha="x")
    c = out["counts"]
    assert c["owner_rows_named"] == 8 and c["owner_rows_found"] == 3 and c["OWNER"] == 3
    rsi = next(e for e in out["entries"] if e.get("owner_row", "").startswith("RSI(14) re-cross"))
    assert rsi["key"].endswith("long|RANGE") and rsi["owner_row_lines_examined"] == 2, "the best-evidenced line stands for the row, and says how many it read"
    assert c["rules_behind_the_rows"] == len({e["rule"] for e in out["entries"]})
    assert out["source"]["holdout"].startswith("never read") and out["caveats"]


def test_the_committed_pre_registration_is_consistent_and_frozen_before_the_final_run():
    pre = json.loads(PREREG.read_text(encoding="utf-8"))
    entries, c = pre["entries"], pre["counts"]
    assert pre["registered"] == "2026-11-21" and "never read" in pre["source"]["holdout"]
    for tier in ("PROVEN", "SMALL_EDGE", "CORRECTED", "DEV_POSITIVE", "DEV_POSITIVE_WINDOWS_NOT_STORED", "LIVE", "OWNER"):
        assert c[tier] == sum(1 for e in entries if tier in e["tiers"]), tier
    assert c["on_the_list"] == len(entries) == len({e["key"] for e in entries})
    assert c["PROVEN"] == 0, "nothing is relabelled to reach a number"
    late = [e for e in entries if "SMALL_EDGE" in e["tiers"]]
    assert [e["key"] for e in late] == ["MY_LATE_DAY_INDEX_CALLS|signal"] and "CORRECTED" in late[0]["tiers"]
    assert all(e["conclusion"] in ql.CONCLUSIONS + ("no record yet",) for e in entries)
    assert all(e["paper_record"] for e in entries), "every row on the list gets a paper record"
    assert sum(c["owner_rows_by_conclusion"].values()) == c["OWNER"]

"""T-2766 (owner decision 6 Nov 2026, "yes, all of it": local-data/reviews/2026-11-05-proof-rule.txt A + B): the one
proof verdict (card_readiness.type_proof) keeps 30+ paper ideas with positive rupee AND R averages after costs and a
backtest that makes money after costs (T-3009 haircut included), and adds: the ideas come from at least 10 trading days,
no one day holds more than 20% of them, and the lower end of the session-clustered 90% bootstrap interval of the rupee
average (whole days resampled, fixed seed, resamples from config) is above zero. A type still at Research (no backtest
evidence) is never proven, so never Ready. Every threshold is one config value (ideas.yaml card_readiness).

Old code: 30 ideas from 2 sessions with a positive mean were proven; one lucky day proved a type.
SIMULATED records and backtest rows; no clock, no Kite, no network, no orders."""
from __future__ import annotations

from backtest.baseline import expectancy_interval
from ideas.ideas import card_readiness, desk_action
from ideas.ideas import type_lifecycle as L
from ideas.paper_scores import clustered_lower_bound, type_records
from ideas.tests.proof_fixtures import spread
from ideas.tests.test_t2688_idea_type_proof import STAGED, SUPPORTED, _verdict, cfg, rec, row  # noqa: F401

def _said(out: dict) -> str:
    """D-013 (owner 12 Nov 2026): the proof verdict is a line on the card (idea_lines), never its watch reason."""
    return next((line for line in out.get("idea_lines") or [] if line.startswith("Type not proven")), "")



def _record(sessions: dict, r: float = 0.1) -> dict:
    values = [v for vals in sessions.values() for v in vals]
    return {"n": len(values), "mean_net_rupees": round(sum(values) / len(values), 2), "mean_net_r": r,
            "sessions": sessions}


def _lucky_day() -> dict:
    """30 ideas over 10 days: one day of three +₹3,000 wins, nine days of three −₹100 losses (mean +₹210)."""
    days = {f"2026-10-{d:02d}": [-100.0] * 3 for d in range(1, 11)}
    days["2026-10-01"] = [3000.0] * 3
    return days


def test_the_new_thresholds_are_named_settings(cfg):  # noqa: F811
    assert (cfg["type_proof_min_sessions"], cfg["type_proof_max_session_share"], cfg["type_proof_ci_level"],
            cfg["type_proof_bootstrap_samples"], cfg["type_proof_bootstrap_seed"]) == (10, 0.2, 0.9, 2000, 293)


def test_too_few_trading_days_is_not_proven_and_says_so(cfg):  # noqa: F811
    seven = _record(spread(35, 200.0, days=7))   # 5 a day = 14% share: only the day count fails
    proof = card_readiness.type_proof(STAGED, {STAGED: seven}, SUPPORTED, cfg)
    assert not proof["proven"] and proof["sessions"] == 7
    assert proof["failing"] == "only 7 trading days so far (needs 10)"
    _, out = _verdict({STAGED: seven}, cfg)
    assert out["desk_action"] == desk_action.TAKE and _said(out).endswith("only 7 trading days so far (needs 10)")


def test_one_day_holding_more_than_a_fifth_of_the_ideas_is_not_proven(cfg):  # noqa: F811
    days = spread(27, 200.0, days=9) | {"2026-10-20": [200.0] * 9}   # 10 days; one holds 9 of 36 = 25%
    proof = card_readiness.type_proof(STAGED, {STAGED: _record(days)}, SUPPORTED, cfg)
    assert not proof["proven"] and proof["max_session_share"] == 0.25
    assert proof["failing"] == "one trading day holds 9 of the 36 ideas (25%; at most 20% allowed)"


def test_a_positive_mean_from_one_lucky_day_is_not_proven(cfg):  # noqa: F811
    days = _lucky_day()
    proof = card_readiness.type_proof(STAGED, {STAGED: _record(days)}, SUPPORTED, cfg)
    assert proof["mean_net_rupees"] == 210.0 and not proof["proven"]     # old code: proven on the +₹210 mean
    assert proof["lower_bound_rupees"] == -100.0
    assert proof["failing"] == ("it is not yet sure to make money: the low end of its 90% range is −₹100 per idea "
                                "after costs (needs above ₹0)")
    assert L.stage(STAGED, SUPPORTED, {STAGED: _record(days)}, cfg)["state"] == L.WATCH


def test_the_bound_resamples_whole_days_not_single_ideas_with_a_fixed_seed():
    days = _lucky_day()
    values = [v for vals in days.values() for v in vals]
    by_trade = expectancy_interval(values, None, 2000, 0.9, 293)["ci"][0]
    assert by_trade > 0   # resampling single ideas would call the lucky day an edge
    assert clustered_lower_bound(days, 2000, 0.9, 293) == -100.0 < by_trade
    assert clustered_lower_bound(days, 2000, 0.9, 293) == clustered_lower_bound(dict(days), 2000, 0.9, 293)
    assert clustered_lower_bound({"2026-10-01": [5.0, 6.0]}, 2000, 0.9, 293) is None   # one day: no interval


def test_a_steady_record_over_enough_days_is_proven(cfg):  # noqa: F811
    days = {f"2026-10-{d:02d}": [150.0, 250.0, 200.0] for d in range(1, 11)}
    proof = card_readiness.type_proof(STAGED, {STAGED: _record(days)}, SUPPORTED, cfg)
    assert proof["proven"] and proof["lower_bound_rupees"] == 200.0
    assert proof["line"].startswith("Type proven: 30 paper ideas, +0.10 R, +₹200 avg over 10 trading days (low end of "
                                    "the 90% range +₹200); backtest +₹40 per trade")


def test_a_record_without_its_days_fails_closed(cfg):  # noqa: F811
    bare = {"n": 40, "mean_net_rupees": 300.0, "mean_net_r": 0.2}
    proof = card_readiness.type_proof(STAGED, {STAGED: bare}, SUPPORTED, cfg)
    assert not proof["proven"] and proof["failing"] == "its trading days could not be read"


def test_research_lifecycle_is_ready_with_the_line(cfg):  # noqa: F811
    good = {STAGED: rec(60, 400.0)}
    assert card_readiness.type_proof(STAGED, good, SUPPORTED, cfg)["proven"]
    proof = card_readiness.type_proof(STAGED, good, [], cfg)   # no backtest evidence: lifecycle RESEARCH
    assert not proof["proven"] and "its lifecycle is still Research" in proof["failing"]
    assert L.stage(STAGED, [], good, cfg)["state"] == L.RESEARCH
    _, out = _verdict(good, cfg, families=[])
    assert out["desk_action"] == desk_action.TAKE and "its lifecycle is still Research" in _said(out)   # D-013


def test_the_ledger_record_carries_its_days():
    rows = [row(i, 100.0) for i in range(4)]
    assert type_records(rows)[STAGED]["sessions"] == {"2026-10-01": [100.0], "2026-10-02": [100.0],
                                                      "2026-10-03": [100.0], "2026-10-04": [100.0]}


def test_the_rule_in_words_names_the_new_checks(cfg):  # noqa: F811
    words = card_readiness.proof_rule(cfg)
    assert words.startswith("30+ paper ideas over 10+ trading days (no day over 20% of them)")
    assert "the low end of the 90% range of the rupee average above zero" in words
    assert words in L.rule_text(cfg) and "could not be read" in L.rule_text(None)

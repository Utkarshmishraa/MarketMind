"""T-2878 / T-2822 (owner decision 5 Nov 2026 10:55): an idea type is proven ONLY when its rupee average after costs
AND its R average are both positive over >= 30 paper ideas (T-2688's count: live-data paper outcomes only) AND the
backtest supports it; ONE proof verdict (card_readiness.type_proof) shared by every reader: the card's reason, the
Desk's proven-types line, the idea-type stages and the research report (stored nightly, read with today's verdict).

Live 5 Nov 09:45: the Desk line said "Proven idea types: Intraday breakdown (option buy) 48 ideas, ₹351 avg,
Intraday breakout (option buy) 100 ideas, ₹147 avg", /api/ideas/performance/summary said both PROVEN (ready to
take), while /api/ideas/idea-types/stages listed both as RESEARCH (no backtest of either type); INTRADAY_BREAKOUT's
paper R average was -0.06 R. Old code: three proof rules (card_readiness.unproven: n + rupees only; type_lifecycle's
ladder: + backtest evidence; the research report: the stored night's copy of the first) that disagreed.
SIMULATED records, cards and backtest rows, fixed clock; no Kite, no network, no orders."""
from __future__ import annotations

from ideas import research_loop as rl
from ideas.ideas import card_readiness, desk_action
from ideas.ideas import type_lifecycle as L
from ideas.tests.proof_fixtures import figures, with_days
from ideas.tests.test_t2688_idea_type_proof import _verdict, cfg  # noqa: F401  (fixture)

BREAKOUT = ("INTRADAY_BREAKOUT", "BUY", "OPTION")
BREAKDOWN = ("INTRADAY_BREAKDOWN", "BUY", "OPTION")
# the live 5 Nov paper records and backtest rows (the backtest tests only the STAGED families)
LIVE_RECORDS = {BREAKOUT: with_days({"n": 100, "mean_net_rupees": 146.97, "mean_net_r": -0.0625}),
                BREAKDOWN: with_days({"n": 48, "mean_net_rupees": 350.64, "mean_net_r": 0.2033})}
LIVE_FAMILIES = [{"family": "STAGED_BREAKDOWN", "side": "PE", "trades": 1389, "expectancy_rs": -186.68,
                  "certification": "NOT_CERTIFIED"},
                 {"family": "STAGED_BREAKOUT", "side": "CE", "trades": 1747, "expectancy_rs": -150.0,
                  "certification": "NOT_CERTIFIED"}]

def _said(out: dict) -> str:
    """D-013 (owner 12 Nov 2026): the proof verdict is a line on the card (idea_lines), never its watch reason."""
    return next((line for line in out.get("idea_lines") or [] if line.startswith("Type not proven")), "")



def _idea(key):
    return {"family": key[0], "side": key[1], "kind": key[2], "events": []}


def _report(proof) -> dict:
    mat = {"by_type": [{"family": k[0], "side": k[1], "kind": k[2], "closed": 120, "expectancy_r": 0.1,
                        "expectancy_r_ci": None, "win_rate": 0.4, "sample": "enough to judge"}
                       for k in (BREAKOUT, BREAKDOWN)]}
    return rl.build_report(session="2026-11-04", mat=mat, backtest={"families": LIVE_FAMILIES}, proof=proof,
                           daily=None, search=None, drift_=None, candidates=[])


def test_every_reader_gives_the_same_answer_for_the_live_5_nov_record(cfg):  # noqa: F811
    proof = lambda key: card_readiness.type_proof(key, LIVE_RECORDS, LIVE_FAMILIES, cfg)  # noqa: E731
    line = card_readiness.proven_types(LIVE_RECORDS, LIVE_FAMILIES, cfg)
    assert line["proven"] == [] and line["text"].startswith("Proven idea types: none yet")
    stages = {tuple(s["type"]): s for s in L.stages(LIVE_FAMILIES, LIVE_RECORDS, cfg)}
    report = {s["family"]: s for s in _report(proof)["status"]}
    for key in (BREAKOUT, BREAKDOWN):
        fact, out = _verdict(LIVE_RECORDS, cfg, _idea(key), families=LIVE_FAMILIES)
        assert out["desk_action"] == desk_action.TAKE and "proven" not in fact   # D-013: a line, never a block
        assert stages[key]["proven"] is False and stages[key]["state"] == L.RESEARCH
        assert report[key[0]]["readiness"] == "NOT PROVEN" and report[key[0]]["readiness_reason"] == fact["unproven"]
    _, breakdown = _verdict(LIVE_RECORDS, cfg, _idea(BREAKDOWN), families=LIVE_FAMILIES)
    assert _said(breakdown) == ("Type not proven yet: 48 paper ideas, +0.20 R, +₹351 avg, but the backtest "
                                         "does not support it yet (no backtest of this type, so its lifecycle is "
                                         "still Research)")


def test_rupees_positive_but_r_negative_is_not_proven(cfg):  # noqa: F811
    supported = [{"family": "INTRADAY_BREAKOUT", "side": "CE", "trades": 900, "expectancy_rs": 60.0}]
    fact, out = _verdict(LIVE_RECORDS, cfg, _idea(BREAKOUT), families=supported)
    assert out["desk_action"] == desk_action.TAKE
    assert _said(out) == ("Type not proven yet: 100 paper ideas, -0.06 R, +₹147 avg, but the R average "
                                   "after costs is not positive")
    assert card_readiness.proven_types(LIVE_RECORDS, supported, cfg)["proven"] == []


def test_a_backtest_that_does_not_support_the_type_is_not_proven(cfg):  # noqa: F811
    good = {BREAKDOWN: LIVE_RECORDS[BREAKDOWN]}
    _, missing = _verdict(good, cfg, _idea(BREAKDOWN), families=[])
    assert "but the backtest does not support it yet (no backtest of this type" in _said(missing)
    losing = [{"family": "INTRADAY_BREAKDOWN", "side": "PE", "trades": 800, "expectancy_rs": -25.0}]
    _, lost = _verdict(good, cfg, _idea(BREAKDOWN), families=losing)
    assert _said(lost).endswith("but the backtest does not support it yet (800 modelled trades, −₹25 per "
                                         "trade after costs)")
    _, unread = _verdict(good, cfg, _idea(BREAKDOWN), families=None)   # not kept yet / unreadable: fails closed
    assert unread["desk_action"] == desk_action.TAKE and "the backtest could not be read" in _said(unread)


def test_all_conditions_met_is_proven_for_every_reader(cfg):  # noqa: F811
    supported = [{"family": "INTRADAY_BREAKDOWN", "side": "PE", "trades": 800, "expectancy_rs": 25.0,
                  "certification": "NOT_CERTIFIED"}]
    good = {BREAKDOWN: LIVE_RECORDS[BREAKDOWN]}
    fact, out = _verdict(good, cfg, _idea(BREAKDOWN), families=supported)
    assert out["desk_action"] == desk_action.TAKE, out
    assert fact["proven"] == ("Type proven: 48 paper ideas, +0.20 R, +₹351 avg over 10 trading days (low end of the "
                              "90% range +₹351); backtest +₹25 per trade over 800 modelled trades")
    assert card_readiness.proven_types(good, supported, cfg)["text"] == (
        "Proven idea types: Intraday breakdown (option buy) 48 ideas, +0.20 R, +₹351 avg")
    assert L.stage(BREAKDOWN, supported, good, cfg)["state"] == L.PROVEN
    verdict = card_readiness.type_proof(BREAKDOWN, good, supported, cfg)
    assert verdict["proven"] and verdict["why"] is None and verdict["n"] == 48


def test_a_stored_report_is_read_with_todays_verdict(cfg):  # noqa: F811
    stored = _report(lambda key: {"proven": True, "why": None})   # last night's body said PROVEN for both
    assert stored["lines"][0] == "2 idea types on paper; 2 proven on paper, the rest not proven yet (they still alert, labelled)."
    now = rl.with_current_proof(stored, lambda key: card_readiness.type_proof(key, LIVE_RECORDS, LIVE_FAMILIES, cfg))
    assert [s["readiness"] for s in now["status"]] == ["NOT PROVEN", "NOT PROVEN"]
    assert now["lines"][0] == "2 idea types on paper; 0 proven on paper, the rest not proven yet (they still alert, labelled)."
    assert all(s["readiness"] == "NOT PROVEN" for s in now["best"] + now["weak"])
    assert rl.with_current_proof(stored, None)["status"][0]["readiness_reason"] == "proof rule unreadable"
    assert rl.with_current_proof(None, None) is None


def test_the_record_carries_the_r_mean_of_the_same_rows():
    from ideas.paper_scores import type_records
    from ideas.tests.test_t2688_idea_type_proof import row
    rows = [row(i, 300.0, family="INTRADAY_BREAKOUT") for i in range(3)] + [row(9, -600.0, family="INTRADAY_BREAKOUT")]
    assert figures(type_records(rows)[BREAKOUT]) == {"n": 4, "mean_net_rupees": 75.0, "mean_net_r": 0.075}

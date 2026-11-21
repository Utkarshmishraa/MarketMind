"""T-4333 stage 1: the one ranked list of every stored result (backtest.research.works_list), on a small synthetic data root.
The tiers, the exact counts and the rule that no row is relabelled to reach a number are what is checked."""
from __future__ import annotations

import gzip
import json
from pathlib import Path

import numpy as np
import pytest

from backtest.research import works_list as wl


def _write(path: Path, body, gz: bool = False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(body)
    if gz:
        path = Path(str(path) + ".gz")
        with gzip.open(path, "wt", encoding="utf-8") as fh:
            fh.write(text)
    else:
        path.write_text(text, encoding="utf-8")


def _line(mean: float, t: float, n: int, fwd_n: int, fwd_mean: float | None, evidence: str = "RESEARCH", grade: str = "NO EDGE") -> dict:
    return {"tier": grade, "primary": {"n": n, "mean": mean, "t": t, "t_cluster": t, "win_pct": 55.0, "days": n, "gross_mean": mean + 0.02, "cost_mean": 0.02},
            "forward": ({"n": fwd_n, "mean": fwd_mean, "win_pct": 50.0, "t": 0.5} if fwd_n else {"n": 0}), "evidence_tier": evidence,
            "spa_t": t, "by_q": 0.01 if evidence != "RESEARCH" else 1.0, "evidence_reasons": [] if evidence != "RESEARCH" else ["below the search's critical t"],
            "reasons": (["not mean>0"] if mean <= 0 else []) + (["not t>=2"] if t < 2 else []) or ["not most neighbours>0"], "neighbours_positive": "0/0",
            "dsr_trials": 1000}


def _series(mean: float, n: int = 80, seed: int = 0) -> dict:
    x = np.random.default_rng(seed).normal(mean, 1.0, n)
    days = [f"{2021 + i // 250}-{1 + (i % 250) // 21:02d}-{1 + i % 21:02d}" for i in range(n)]
    return {d: round(float(v), 4) for d, v in zip(days, x)}


def _rule(name: str, line: dict, state: str = "OK") -> dict:
    return {"name": name, "title": f"Title of {name}", "state": state, "universe": ["NIFTY"], "timeframe": "5minute", "costs": "futures",
            "sides": "long", "registered": "2026-11-08", "tiers": {"signal": line}}


@pytest.fixture()
def root(tmp_path: Path) -> Path:
    rules = [
        _rule("A_PASSES_ALL", _line(0.20, 6.0, 900, 40, 0.3, evidence="CONFIRMED")),
        _rule("B_CORRECTED", _line(0.18, 5.0, 800, 3, 0.4, evidence="CONFIRMED")),
        _rule("C_PROMISING", _line(0.15, 2.6, 400, 35, 0.2)),
        _rule("D_DEV_ONLY", _line(0.14, 2.4, 300, 0, None)),
        _rule("E_CHANCE", _line(0.05, 1.0, 300, 0, None)),
        _rule("F_LOSING", _line(-0.10, -2.0, 300, 0, None)),
        _rule("G_FORWARD_LOSES", _line(0.14, 2.5, 300, 32, -0.2)),
        _rule("CONTROL_EVERY3", _line(0.3, 5.0, 300, 0, None)),
        {**_rule("H_WAITING", _line(0.3, 5.0, 300, 0, None)), "tiers": {"signal": {"tier": "NOT SCORED YET"}}, "state": "WAITING_BUDGET"},
    ]
    _write(tmp_path / "backtest" / "research_rules" / "latest.json",
           {"schema": "research_rules/1", "session": "2026-11-18", "built_at": "x", "tries_counted": 5000, "rules": rules,
            "search_correction": {"critical_t": 3.78, "fdr": {"passed": 2}}, "coverage": {"lines_registered": 100},
            "development": {"span": ["2018-01-01", "2024-04-25"], "holdout_from": "2024-04-30"}})
    for i, r in enumerate(rules):
        if r["name"].startswith("CONTROL_") or r["state"] != "OK":
            continue
        mean = r["tiers"]["signal"]["primary"]["mean"]
        _write(tmp_path / "backtest" / "research_rules" / "dev" / f"{r['name']}.json", {"series": {"signal\tprimary": _series(mean * 3, seed=i)}}, gz=True)
    trades = []
    def trade(family, side, layer, session, net, risk=1000.0):
        trades.append({"family": family, "side": side, "layer": layer, "interval": "5minute", "session": session, "entry_at": f"{session}T10:00:00",
                       "symbol": "X", "net_rupees": net, "risk_rupees": risk})
    for i in range(60):   # development: a winner (+500 on 1000 at risk, 55 % of the time)
        trade("TRIAL_NIFTY_ORB60", "PE", "MODELLED", f"2023-{1 + i // 28:02d}-{1 + i % 28:02d}", 600.0 if i % 20 < 12 else -300.0)
    for i in range(40):   # forward paper sessions after the 2026-11-05 registration: it keeps winning
        trade("TRIAL_NIFTY_ORB60", "PE", "MODELLED", f"2026-12-{1 + i % 28:02d}", 300.0 if i % 3 else -300.0)
    for i in range(60):   # a losing idea type with a recorded-price record
        trade("INTRADAY_44EMA_PULLBACK", "CE", "MODELLED", f"2023-{1 + i // 28:02d}-{1 + i % 28:02d}", -600.0 if i % 3 else 400.0)
    for i in range(35):
        trade("INTRADAY_44EMA_PULLBACK", "CE", "REAL_OPTION", f"2026-11-{1 + i % 28:02d}", -500.0 if i % 4 else 200.0)
    (tmp_path / "backtest" / "trades.jsonl").write_text("\n".join(json.dumps(t) for t in trades), encoding="utf-8")
    return tmp_path


def test_every_rule_lands_in_its_tier_and_the_order_is_best_first(root: Path) -> None:
    body = wl.build(root)
    by = {r["key"].split("|")[0]: r for r in body["rows"] if r["kind"] == "RULE_LINE"}
    assert by["A_PASSES_ALL"]["tier"] == "PASSES"
    assert by["B_CORRECTED"]["tier"] == "CORRECTED"
    assert by["C_PROMISING"]["tier"] == "PROMISING"
    assert by["D_DEV_ONLY"]["tier"] == "DEV_ONLY"
    assert by["E_CHANCE"]["tier"] == "WITHIN_CHANCE"
    assert by["F_LOSING"]["tier"] == "NO_EDGE"
    assert by["G_FORWARD_LOSES"]["tier"] == "DEV_ONLY" and by["G_FORWARD_LOSES"]["confirmation"]["state"] == "NEGATIVE"
    order = [code for code, _ in wl.TIERS]
    ranks = [order.index(r["tier"]) for r in body["rows"]]
    assert ranks == sorted(ranks) and [r["rank"] for r in body["rows"]] == list(range(1, len(body["rows"]) + 1))


def test_counts_are_exact_and_a_grade_is_never_changed(root: Path) -> None:
    body = wl.build(root)
    c = body["counts"]
    rules = [r for r in body["rows"] if r["kind"] == "RULE_LINE"]
    assert not any(r["rule"].startswith("CONTROL_") or r["rule"] == "H_WAITING" for r in rules)   # a control and a not-scored line are no result
    assert c["lines_not_scored_yet"] == 1
    assert c["passes_correction"] == 2 and c["passes_correction_and_confirmed"] == 1
    assert c["tiers"]["PASSES"] == 1 and c["tiers"]["CORRECTED"] == 1
    assert c["tiers"]["PROMISING"] == 2          # the C rule line and the confirmed paper trial
    assert sum(c["tiers"].values()) == c["results"] == len(body["rows"])
    assert {r["grade"] for r in rules} == {"NO EDGE"}                   # the library's own grade words, stored ones, unchanged
    assert c["grades"] == {"NO EDGE": len(rules)}


def test_confirmation_needs_the_minimum_record_and_a_positive_mean(root: Path) -> None:
    rows = {r["key"].split("|")[0]: r for r in wl.build(root)["rows"] if r["kind"] == "RULE_LINE"}
    assert rows["B_CORRECTED"]["confirmation"]["state"] == "WAITING" and rows["B_CORRECTED"]["confirmation"]["n"] == 3
    assert rows["A_PASSES_ALL"]["confirmation"]["state"] == "POSITIVE"
    assert rows["D_DEV_ONLY"]["confirmation"]["state"] == "NONE"


def test_a_rule_line_risk_is_in_average_loss_units_not_called_r(root: Path) -> None:
    row = next(r for r in wl.build(root)["rows"] if r["key"].startswith("A_PASSES_ALL"))
    risk = row["risk"]
    assert risk["unit"] == "average loss" and "not an R" in risk["unit_words"]
    assert risk["monte_carlo"]["block"]["paths"] >= 5000 and risk["kelly"]["full"] is not None
    losing = next(r for r in wl.build(root)["rows"] if r["key"].startswith("F_LOSING"))
    assert "monte_carlo" not in losing["risk"] and "mean is not positive" in losing["risk"]["detail"]


def test_live_idea_types_use_their_own_stop_for_r_and_the_forward_record_after_registration(root: Path) -> None:
    rows = {r["key"]: r for r in wl.build(root)["rows"] if r["kind"] == "LIVE_FAMILY"}
    orb = rows["TRIAL_NIFTY_ORB60|PE|MODELLED"]
    assert orb["development"]["n"] == 60 and orb["development"]["net_positive"] is True
    assert orb["risk"]["unit"] == "R" and orb["risk"]["kelly"]["full"] > 0
    assert orb["confirmation"]["n"] == 40 and orb["confirmation"]["state"] == "POSITIVE"
    assert orb["confirmation"]["registered"] == "2026-11-05" and orb["correction"]["state"] == "NOT_RUN"
    assert orb["tier"] == "PROMISING"        # development t of 2 or more, confirmed on the forward sessions, no correction run: never "passes"
    ema = rows["INTRADAY_44EMA_PULLBACK|CE|MODELLED"]
    assert ema["tier"] == "NO_EDGE" and ema["development"]["net_positive"] is False
    assert ema["confirmation"]["n"] == 35 and ema["confirmation"]["state"] == "NEGATIVE"
    assert "recorded option prices" in ema["confirmation"]["basis"]


def test_a_missing_source_is_said_never_an_empty_list(tmp_path: Path) -> None:
    body = wl.build(tmp_path)
    assert body["state"] == "UNAVAILABLE" and body["rows"] == []
    assert body["sources"]["research_rules"]["state"] == "UNAVAILABLE" and body["sources"]["families"]["state"] == "UNAVAILABLE"


def test_clustered_t_treats_a_session_as_one_unit() -> None:
    values = [1.0, 1.0, 1.0, -1.0, 2.0, 2.0]
    assert wl.clustered_t(values, ["a", "a", "a", "b", "c", "c"]) is not None
    assert wl.clustered_t(values, ["a"] * 6) is None
    assert wl.clustered_t([1.0, 2.0], ["a", "b"]) is None


def test_the_label_says_research_paper_simulated(root: Path) -> None:
    body = wl.build(root)
    assert "RESEARCH" in body["label"] and "PAPER" in body["label"] and "SIMULATED" in body["label"] and "NOT CERTIFIED" in body["label"]
    assert body["risk_fraction"] == pytest.approx(0.005)


def test_no_edge_is_split_into_what_it_means_and_the_grade_is_never_changed():
    """T-4333 (owner 21 Nov 2026: "how do we decide no edge"): the library's one NO EDGE word is shown as what it means; the stored grade stays."""
    s = wl.state_of
    assert s("NO EDGE", -0.1, 500, ["not mean>0", "not t>=2"], "0/0")["code"] == "LOSES"
    assert s("NO EDGE", 0.3, 20, ["not n>=30"], "0/0")["code"] == "TOO_FEW"
    assert s("NO EDGE", 0.05, 500, ["not t>=2", "not BH q<=0.1"], "0/0")["code"] == "CHANCE"
    assert s("NO EDGE", 0.17, 2000, ["not most neighbours>0"], "0/0")["words"] == "Cannot be graded: no neighbour readings declared"
    one = s("NO EDGE", 0.17, 2000, ["not BH q<=0.1"], "3/4")
    assert one["code"] == "HELD_ONE" and "false-discovery" in one["words"] and len(one["checks"]) == 1
    assert s("NO EDGE", 0.17, 2000, ["not most neighbours>0"], "1/4")["code"] == "HELD_ONE"     # neighbours declared but they disagree: a named check
    many = s("NO EDGE", 0.17, 2000, ["not most neighbours>0", "not BH q<=0.1"], "0/0")
    assert many["code"] == "HELD_MANY" and len(many["checks"]) == 2
    assert s("SMALL EDGE", 0.17, 2000, [], "4/4")["code"] == "GRADED"
    assert s("NOT SCORED YET", None, None, [], None)["code"] == "NOT_SCORED"


def test_every_row_carries_its_state_and_the_counts_say_how_many_are_held_back_by_one_check(root: Path) -> None:
    body = wl.build(root)
    assert all(r.get("state", {}).get("words") for r in body["rows"])
    rules = {r["key"].split("|")[0]: r for r in body["rows"] if r["kind"] == "RULE_LINE"}
    assert rules["F_LOSING"]["state"]["code"] == "LOSES" and rules["E_CHANCE"]["state"]["code"] == "CHANCE"
    assert rules["D_DEV_ONLY"]["state"]["code"] in ("HELD_ONE", "HELD_MANY", "NO_NEIGHBOURS")
    assert rules["D_DEV_ONLY"]["grade"] == "NO EDGE", "the library grade is stored as it was"
    held = body["counts"]["held_back"]
    assert set(held) == {"only_neighbours_missing", "one_check", "only_false_discovery_check"} and body["counts"]["states"]

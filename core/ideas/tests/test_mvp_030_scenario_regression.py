"""MVP 030 (owner 11 Nov 2026): the scenario regression suite holds, for every scenario, a positive and a negative case,
and the lane's edge cases: a stale quote, missing data, an expired contract, a duplicate event (the same close twice,
also after a restart). The collector's reconnect cases live with the collector (core/collector/tests:
test_collector.py test_drop_and_reconnect_records_gap_without_duplicate_bars, test_mvp_raw_capture.py
test_a_dropped_extra_connection_reconnects_with_backoff_and_a_stale_callback_is_ignored).

* the inventory: every rule scenario of rules.RULES has its own test in test_t3299_scenario_rules.py that asserts a
  SETUP and a case that is not one (NONE or NOT_QUALIFIED); B1 / R (the baseline) and T1 have theirs named below, so a
  new scenario cannot ship without both;
* the cases that were missing at the lane: an expired chain refuses with no contract and reads no quote; a close
  decided twice in the same minute or by a fresh runner after a restart is decided once; a day with no 1-minute bars
  refuses with the reason once a session.
Fixed clock, SIMULATED bars and quotes (the fixtures of test_t3299_scenario_lane).
"""
from __future__ import annotations

import ast
from datetime import date
from pathlib import Path

from ideas.ideas.option_lane.scenarios import regime_state, rules
from shared.contracts.option_contract import Contract
from ideas.tests import test_t3299_scenario_lane as lane_tests
from ideas.tests.test_t3299_scenario_lane import Lane, _env, _inbox, _log, _params, store  # noqa: F401 - fixture

HERE = Path(__file__).resolve().parent
GONE = date(2026, 11, 3)   # expired before the fixture day (6 Nov 2026)


def _tests_of(name: str) -> dict[str, str]:
    tree = ast.parse((HERE / name).read_text(encoding="utf-8"))
    return {n.name: ast.get_source_segment((HERE / name).read_text(encoding="utf-8"), n)
            for n in tree.body if isinstance(n, ast.FunctionDef) and n.name.startswith("test_")}


def test_every_rule_scenario_has_a_positive_and_a_negative_case():
    tests = _tests_of("test_t3299_scenario_rules.py")
    for sid in rules.RULES:
        own = [src for name, src in tests.items() if name.startswith(f"test_{sid.lower()}_")]
        assert own, f"{sid}: no test of its own in test_t3299_scenario_rules.py"
        body = "\n".join(own)
        assert "evaluate.SETUP" in body, f"{sid}: no positive case"
        assert "evaluate.NONE" in body or "evaluate.NOT_QUALIFIED" in body, f"{sid}: no negative case"


def test_the_baseline_scenarios_and_t1_have_their_positive_and_negative_cases():
    lane = _tests_of("test_t3299_scenario_lane.py")
    router = _tests_of("test_t3291_regime_router.py")
    named = {
        "B1": [lane["test_the_baseline_reproduces_the_same_decisions_with_or_without_the_scenarios"],   # alert / veto
               lane["test_switching_b1_off_refuses_the_uptrend_triggers"]],
        "R": [router["test_a_sideways_market_judges_with_the_sideways_rule"]],
        "D": [router["test_a_downtrend_set_off_is_refused_regime_with_the_owners_words_kept_on_paper_never_on_the_desk"],
              _tests_of("test_t3658_index_lane_owner_16_nov.py")["test_a_downtrend_index_put_fires_through_the_d_rule"]],
        "T1": [lane["test_a_transition_runs_only_what_t1_allows"],
               _tests_of("test_t3299_scenario_rules.py")["test_t1_lets_only_its_listed_scenarios_run_in_a_transition_and_nothing_when_uncertain"]],
    }
    assert "ALERTED" in named["B1"][0] and "scenario_off" in named["B1"][1]
    assert "REFUSED" in named["D"][0] and "ALERTED" in named["D"][1]   # owner 16 Nov 2026: set off refuses, on fires
    assert "sideways" in named["R"][0]
    assert "allowed" in named["T1"][1] or "allows" in named["T1"][1]


def _expired(root: str, mid: int, step: int) -> list[Contract]:
    return [Contract(f"{root}26NOV{k}{side}X", k * 10 + (5 if side == "CE" else 6), root, GONE, float(k), side,
                     75 if root == "NIFTY" else 30, 0.05, "NFO")
            for side in ("CE", "PE") for k in range(mid - 5 * step, mid + 5 * step + 1, step)]


def test_an_expired_chain_refuses_with_no_contract_and_reads_no_quote(store, monkeypatch):  # noqa: F811
    monkeypatch.setattr(regime_state, "environment", _env("sideways"))
    monkeypatch.setattr(lane_tests, "CHAINS", {"NIFTY": _expired("NIFTY", 24000, 50),
                                               "BANKNIFTY": _expired("BANKNIFTY", 24000, 50)})
    lane = Lane(store, _params(("R2",)))
    (result,) = lane.run(65)
    assert result.state == "NO_CONTRACT" and result.contract is None and lane.reads == []
    assert result.check["words"].startswith("Not alerted: no contract for the rule")
    assert not any(r["state"] == "ALERTED" for r in _log(store))


def test_a_close_decided_twice_or_after_a_restart_is_decided_once(store, monkeypatch):  # noqa: F811
    monkeypatch.setattr(regime_state, "environment", _env("sideways"))
    (first,) = Lane(store, _params(("R2",))).run(65)
    assert first.state == "ALERTED"
    assert Lane(store, _params(("R2",))).run(65) == []          # the same close again (a second pass, a restart)
    assert [r["state"] for r in _log(store)] == ["ALERTED"] and len(_inbox(store)) == 1


def test_a_day_with_no_one_minute_bars_refuses_with_the_reason_once(store, monkeypatch):  # noqa: F811
    monkeypatch.setattr(regime_state, "environment", _env("sideways"))
    lane = Lane(store, _params(("R2",)), candles=[])
    refused = lane.run(65)
    assert {r.side for r in refused} == {"CE", "PE"}                          # each side of R2 says why
    assert all(r.state == "REFUSED" and r.check["failed_check"] == "scenario_data" for r in refused)
    assert all("no NIFTY 1-minute bars today" in r.check["words"] for r in refused)
    assert lane.run(66) == [] and _inbox(store) == [] and lane.reads == []   # once a session, never in Ideas

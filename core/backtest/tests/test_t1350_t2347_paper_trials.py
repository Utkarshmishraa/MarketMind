"""T-1350 / T-2347 forward PAPER trials with a DAILY comparison (owner 30 Oct 2026 07:05; the switch stays OFF live).

T-1350: cancel a pending staged idea whose premium closes at / below its stop before entry, 10 sessions; each day lists
the ideas the rule would have cancelled and what the live rule made on them. T-2347: STAGED_BREAKDOWN PE with the
managed exit and a 10 % cost-share cap, 40 sessions. Old behaviour: no forward record of either, so the owner's
decision had no daily evidence. SIMULATED rows only; nothing reaches Kite, a live rule or an order."""
import json
from pathlib import Path

import yaml

from backtest.tools import forward_paper_trial as fpt

MIA = Path(fpt.__file__).resolve().parents[2]


def _row(i, family="STAGED_BREAKDOWN", entered=True, outcome="STOP_FIRST", net=-100.0, managed=None):
    return {"id": f"id{i}", "session": "2026-10-30", "symbol": f"S{i}", "family": family, "entered": entered,
            "outcome": outcome, "entry_at": "2026-10-30T10:00:00+05:30", "net": net, "managed_net": managed}


RUNS = {
    "LIVE_RULE": [_row(1, net=-300.0), _row(2, outcome="T1_BEFORE_STOP", net=500.0),
                  _row(3, family="STAGED_BREAKOUT", net=50.0)],
    "CANCEL_BELOW_STOP": [_row(1, entered=False, outcome="NOT_TRIGGERED", net=None),
                          _row(2, entered=False, outcome="NOT_TRIGGERED", net=None),
                          _row(3, family="STAGED_BREAKOUT", net=50.0)],
    "MANAGED_EXIT_COST_CAP_10": [_row(1, net=-300.0, managed=-120.0), _row(2, entered=False, net=None)],
}


def test_the_live_rule_switch_stays_off_and_the_trials_are_paper_only():
    ideas = yaml.safe_load((MIA / "config" / "ideas.yaml").read_text(encoding="utf-8"))
    assert ideas["staged"]["cancel_premium_below_stop"] is False                 # owner: paper only
    assert ideas["staged"]["loss_filters"]["cost_share"]["max_pct"] == 7.5        # T-2757 owner decision (was 15.0)
    assert fpt.TRIALS["T-1350"]["sessions"] == 10 and fpt.TRIALS["T-2347"]["sessions"] == 40
    assert fpt.RULE_VARIANTS["LIVE_RULE"]["overrides"] == {}                      # the live config as it runs


def test_t1350_daily_report_lists_the_cancelled_ideas_with_the_live_result():
    day = fpt.daily_comparison("T-1350", "2026-10-30", {v: RUNS[v] for v in fpt.TRIALS["T-1350"]["variants"]})
    assert [r["id"] for r in day["cancelled_by_rule"]] == ["id1", "id2"]
    assert day["live_rule_net_of_cancelled"] == 200.0 and day["cancelled_that_reached_t1"] == 1
    assert day["difference_vs_live_rule"] == -200.0          # the rule gave up +500 and saved -300
    assert "PAPER TRIAL" in day["label"] and "would have been cancelled" in day["plain"]


def test_t2347_scores_pe_only_with_the_managed_exit():
    nets = fpt.rule_nets("T-2347", {v: RUNS[v] for v in fpt.TRIALS["T-2347"]["variants"]})
    assert nets == {"LIVE_RULE": [-300.0, 500.0], "MANAGED_EXIT_COST_CAP_10": [-120.0]}   # CE row left out


def test_nightly_records_daily_once_and_stops_after_the_planned_sessions(tmp_path, monkeypatch):
    calls = []

    def rules(root, session, variants, memo):
        for v in variants:
            if v not in memo:
                calls.append(v)
                memo[v] = RUNS[v]
        return {v: memo[v] for v in variants}
    monkeypatch.setitem(fpt.TRIALS["T-1350"], "sessions", 2)
    monkeypatch.setattr(fpt, "staged_input", lambda root, session: {"symbols": 1, "session_bars": True})
    staged = lambda root, session, variants: {v: [] for v in variants}   # noqa: E731
    rec = lambda ledger, trial, session, paths, layers: 0                 # noqa: E731
    extract = lambda layer, path, since: None                             # noqa: E731
    got = fpt.nightly("2026-10-30", tmp_path, extract, rec, staged, rules)
    assert got["T-1350"] == 2 and got["T-2347"] == 2
    assert calls.count("LIVE_RULE") == 1                                  # one engine run shared by both trials
    daily = json.loads((tmp_path / "forward_trials" / "2026-10-30" / "daily_T-1350.json").read_text())
    assert daily["live_rule_net_of_cancelled"] == 200.0
    assert (tmp_path / "forward_trials" / "2026-10-30" / "daily_T-2347.json").is_file()
    assert fpt.nightly("2026-10-30", tmp_path, extract, rec, staged, rules)["T-1350"] == 0   # recorded once
    fpt.nightly("2026-11-02", tmp_path, extract, rec, staged, rules)
    assert fpt.nightly("2026-11-03", tmp_path, extract, rec, staged, rules)["T-1350"] == "complete (2 sessions)"
    report = fpt.report(tmp_path / "forward_trials" / "ledger.jsonl")["trials"]["T-1350"]
    assert report["sessions_recorded"] == 2 and report["sessions_planned"] == 2

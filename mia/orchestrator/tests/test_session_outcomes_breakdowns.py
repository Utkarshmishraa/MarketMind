"""T-471 (04 §8): session outcomes compared by regime, backtest gate verdict and entry hour, each with n and "too few to
judge" under 20 decided ideas; "taken vs not" is UNAVAILABLE until the record holds the user's take."""
from orchestrator.session_outcomes import LIVE, MIN_JUDGE_N, comparisons, summarise


def row(outcome, regime="TREND", verdict="PASS", at="2026-10-08T04:05:00+00:00"):   # 09:35 IST
    return {"provenance": LIVE, "outcome": outcome, "family": "F", "net_rupees_1_lot": None, "failure_code": None,
            "levels_valid": True, "regime_label": regime, "gates": {"backtest": {"verdict": verdict}}, "entry_at": at}


def test_buckets_have_n_and_say_too_few_below_20():
    rows = [row("T1_BEFORE_STOP"), row("STOP_FIRST"), row("EXPIRED", regime="RANGE", verdict="HOLD",
                                                          at="2026-10-08T08:40:00+00:00"), row("OPEN"), row("NOT_ENTERED")]
    c = comparisons(rows)
    assert c["by_regime"]["TREND"] == {"n": 2, "t1": 1, "stop_first": 1, "expired": 0, "win_rate": None,
                                       "note": f"too few to judge (n=2, needs {MIN_JUDGE_N})"}
    assert c["by_gate_verdict"]["HOLD"]["n"] == 1
    assert set(c["by_hour"]) == {"09:00", "14:00"}
    assert c["taken_vs_not"]["status"] == "UNAVAILABLE" and c["taken_vs_not"]["reason"]


def test_a_rate_only_from_20_decided():
    rows = [row("T1_BEFORE_STOP")] * 12 + [row("STOP_FIRST")] * 8
    b = comparisons(rows)["by_regime"]["TREND"]
    assert b["n"] == 20 and b["win_rate"] == 0.6 and b["note"] is None


def test_unknown_keys_are_named_unknown_and_summary_carries_comparisons():
    rows = [{**row("STOP_FIRST"), "regime_label": None, "gates": {}, "entry_at": None}]
    s = summarise(rows)
    assert s["comparisons"]["by_regime"] == {"UNKNOWN": s["comparisons"]["by_regime"]["UNKNOWN"]}
    assert "NONE" in s["comparisons"]["by_gate_verdict"] and "UNKNOWN" in s["comparisons"]["by_hour"]

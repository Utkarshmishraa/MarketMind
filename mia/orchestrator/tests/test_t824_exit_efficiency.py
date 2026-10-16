"""T-824 (05 §10.7): exit efficiency per closed idea, net R at the actual exit over the best R after entry; RESEARCH
only, INSUFFICIENT SAMPLE below the floor. SIMULATED rows."""
from orchestrator import session_outcomes as so


def test_net_r_over_best_r_after_costs():
    got = so.exit_efficiency(1.5, 0.1, 2.0)
    assert got["value"] == 0.7 and got["net_r"] == 1.4 and got["best_r"] == 2.0
    assert got["label"].startswith("RESEARCH") and got["reason"] is None
    assert so.exit_efficiency(-1.0, 0.1, 0.8)["value"] == -1.375   # in favour, then closed at the stop
    assert so.exit_efficiency(1.0, None, 2.0)["reason"] == "costs unknown: net R = gross R"


def test_not_computable_when_never_in_favour_or_not_closed():
    never = so.exit_efficiency(-1.0, 0.1, 0.0)
    assert never["value"] is None and "never in favour" in never["reason"]
    assert so.exit_efficiency(None, 0.1, 1.0) is None and so.exit_efficiency(1.0, 0.1, None) is None


def test_t849_a_tiny_best_move_is_not_a_ratio():
    """Live 16 Oct: -27.7 from a ~0.04 R best excursion. Under 0.25 R the ratio is not computable, with why."""
    tiny = so.exit_efficiency(-1.0, 0.1, 0.04)
    assert tiny["value"] is None and "too small to judge" in tiny["reason"]
    assert so.exit_efficiency(-1.0, 0.1, 0.25)["value"] == -4.4   # at the floor it is computed


def test_summary_needs_the_sample_floor():
    row = lambda v: {"exit_efficiency": {"value": v}}
    few = so.exit_efficiency_summary([row(0.5)] * (so.MIN_JUDGE_N - 1))
    assert few["median"] is None and few["state"].startswith("INSUFFICIENT SAMPLE")
    enough = so.exit_efficiency_summary([row(v / 10) for v in range(so.MIN_JUDGE_N)])
    assert enough["state"] == "OK" and enough["n"] == so.MIN_JUDGE_N and enough["median"] == round((9 + 10) / 20, 3)

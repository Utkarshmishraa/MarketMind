"""T-1353 / T-1354 study tool: the replayed rules on SIMULATED idea timelines (no data files, no engine run)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from replay_lab.tools import direction_rules_study as study

T0 = datetime(2026, 10, 22, 4, 0, tzinfo=timezone.utc)   # 09:30 IST


def line(idea_id, opt, post, act=None, end=None, net=None, outcome=None):
    m = lambda x: None if x is None else T0 + timedelta(minutes=x)  # noqa: E731
    return {"id": idea_id, "session": "2026-10-22", "symbol": "DRSIM", "family": "STAGED", "option_type": opt,
            "since": m(post),
            "direction": study.DIRECTION[opt], "post": m(post), "act": m(act), "end": m(end), "entered": act is not None,
            "net": net, "outcome": outcome, "payload": {"kind": "OPTION", "side": "BUY", "contract": {"option_type": opt}}}


def test_direction_arbiter_study_withdraws_only_a_pending_older_side_and_holds_a_newer_activation():
    ce = line("ce", "CE", 0, act=200, end=260, net=-500.0, outcome="STOP_FIRST")      # pending when pe posts at 60
    pe = line("pe", "PE", 60, act=90, end=150, net=800.0, outcome="T1_BEFORE_STOP")   # activates while ce is live
    out = study.arbiter([ce, pe])
    assert [(p["newer"], p["older"], p["older_state"]) for p in out["pairs"]] == [("pe", "ce", "PENDING")]
    assert set(out["withdraw_older"]) == {"ce"} and set(out["hold_newer"]) == {"pe"}
    removed = study.compare([ce, pe], set(out["withdraw_older"]))["all"]["removed"]
    assert removed["net_rupees"] == -500.0 and removed["activated"] == 1


def test_direction_arbiter_study_an_active_or_ended_older_side_is_never_withdrawn():
    active = line("ce", "CE", 0, act=30, end=400)
    ended = line("ce2", "CE", 0, end=40)
    pe = line("pe", "PE", 60, act=500)
    out = study.arbiter([active, ended, pe])
    assert [p["older"] for p in out["pairs"]] == ["ce"] and out["withdraw_older"] == {}
    assert out["hold_newer"] == {}                                      # ce ended (400) before pe activated (500)


def test_intraday_regime_study_reads_the_latest_closed_bar():
    regimes = {"2026-10-22": [(T0, "RANGE_BOUND"), (T0 + timedelta(minutes=5), "BREAKDOWN_FORMING")]}
    assert study.regime_at(regimes, "2026-10-22", T0 + timedelta(minutes=4)) == "RANGE_BOUND"
    assert study.regime_at(regimes, "2026-10-22", T0 + timedelta(minutes=5)) == "BREAKDOWN_FORMING"
    ce = line("ce", "CE", 6, act=7)
    out = study.intraday([ce], regimes)
    assert ce["align_act"] == "AGAINST" and set(out["held"]) == {"ce"}

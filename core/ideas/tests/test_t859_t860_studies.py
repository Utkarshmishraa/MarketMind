"""T-859 / T-860 replay studies (report only): the stop-floor / bid-stop slippage replay and the late-trigger re-score
of the pre-registered T-557 cut-offs. SIMULATED bars, quotes and candidates only (no Kite, no database, no orders)."""
from __future__ import annotations

from datetime import date, datetime, time, timedelta

from ideas.ideas.options import Contract
from ideas.ideas.params import load_params
from ideas.ideas.series import IST, Bar
from option_charges import load_costs
from backtest.tools import late_trigger_study as lts
from backtest.tools import stop_slippage_study as sss
from backtest.tools.target_exit_study import Candidate

DAY = date(2026, 10, 16)
PARAMS = load_params()["staged"]


def at(hm: str, s: int = 0) -> datetime:
    return datetime.combine(DAY, datetime.strptime(hm, "%H:%M").time(), IST) + timedelta(seconds=s)


def bar(hm, o, h, l, c):
    return Bar(at(hm), o, h, l, c, 0)


def idea(stop, symbol="X26OCT100PE", act="10:20", family="STAGED_BREAKDOWN"):
    detail = {"stop": stop, "targets": [12.0, 14.0, 16.0]}
    return {"idea_id": symbol, "kind": "OPTION", "family": family, "entry": 10.0, "stop": stop, "targets": [12.0, 14.0, 16.0],
            "contract": {"tradingsymbol": symbol},
            "events": [{"type": "IDEA", "at": at("10:10").isoformat(), "price": 10.0, "detail": detail},
                       {"type": "ACTIVATED", "at": at(act).isoformat(), "price": 10.0, "detail": detail}]}


GAP_BARS = [bar("10:20", 10.0, 10.5, 9.5, 9.8), bar("10:21", 7.5, 7.8, 7.0, 7.2)]   # opens through the 8.0 stop


def test_t859_study_candle_gap_floor_and_bid_stop():
    tapes = {"X26OCT100PE": [(at("10:20", 50), {"bidprice": 8.4}), (at("10:21", 20), {"bidprice": 7.9})]}
    report = sss.study([idea(8.0), idea(9.0, symbol="Y26OCT100PE")], lambda s: list(GAP_BARS), tapes,
                       lambda d: datetime.combine(d, time(15, 15), IST), PARAMS)
    x, y = report["rows"]
    live = x["variants"]["floor 12"]
    assert live["exit"] == "STOP_HIT" and live["fill"] == 7.5 and live["floor_binding"] is False
    assert live["r_beyond_fill"] == 0.25 and live["r_beyond_bar_low"] == 0.5
    assert x["variants"]["floor 17.5"]["stop"] == 8.0                     # 10 x 0.825 = 8.25 is tighter: not applied
    assert live["bid_stop"] == {"state": "STOPPED", "quotes": 2, "at": at("10:21", 20).isoformat(), "fill": 7.9,
                                "r_beyond_fill": 0.05}
    # a 10 % stop: both floors widen it (12 % -> 8.8, 17.5 % -> 8.25); no tape for that contract
    assert y["variants"]["floor 12"]["stop"] == 8.8 and y["variants"]["floor 17.5"]["stop"] == 8.25
    assert y["variants"]["floor 17.5"]["floor_binding"] is True and y["variants"]["floor 12"]["bid_stop"]["state"] == "NO_TAPE"
    fam = report["summary"]["STAGED_BREAKDOWN"]
    assert fam["floor 12"]["stop_exits"] == 2 and fam["floor 12"]["floor_binding"] == 1
    assert fam["floor 12"]["bid_stop"] == {"with_tape": 1, "stopped_on_bid": 1,
                                           "r_beyond_fill": {"n": 1, "mean": 0.05, "max": 0.05}}
    assert fam["stop_pct_below_entry"] == {"min": 10.0, "max": 20.0}


def test_t859_study_bid_never_at_stop_and_plan_exit_window():
    tapes = {"X26OCT100PE": [(at("10:20", 50), {"bidprice": 8.4})]}
    calm = [bar("10:20", 10.0, 10.2, 9.8, 10.0), bar("15:14", 10.0, 10.1, 9.9, 10.05), bar("15:20", 9.0, 9.0, 1.0, 1.0)]
    report = sss.study([idea(8.0)], lambda s: calm, tapes, lambda d: datetime.combine(d, time(15, 15), IST), PARAMS)
    res = report["rows"][0]["variants"]["floor 12"]
    assert res["exit"] == "PLAN_EXIT" and res["fill"] == 10.05      # the 15:20 bar is after the plan exit: never used
    assert res["bid_stop"] == {"state": "NOT_STOPPED_ON_TAPE", "quotes": 1}


def cand(act_hm: str, premium: list[Bar]) -> Candidate:
    contract = Contract("X26OCT100CE", 1, "X", date(2026, 10, 27), 100.0, "CE", 100)
    return Candidate("REAL_OPTION", "X", DAY, contract, 10.0, at(act_hm) - timedelta(minutes=10), at(act_hm), 8.0,
                     [12.0, 14.0, 16.0], 100.0, 2.0, premium)


def test_t860_cutoffs_drop_late_activations_and_report_what_they_avoided():
    early = cand("10:00", [bar("10:01", 10.0, 12.5, 9.9, 12.2), bar("10:02", 12.2, 14.5, 12.0, 14.2),
                           bar("10:03", 14.2, 16.5, 14.0, 16.2)])                    # all three targets
    midday = cand("13:00", [bar("13:01", 10.0, 10.1, 9.0, 9.2), bar("13:02", 9.2, 9.3, 7.5, 7.6)])   # stopped
    late = cand("14:50", [bar("14:51", 10.0, 10.1, 7.9, 8.0)])                       # stopped, 25 min before 15:15
    report = lts.score([early, midday, late], PARAMS, __import__('option_charges').costs_on_base(load_costs(), None), lambda d: (time(15, 15), None))
    v = report["variants"]
    b0, e1, e2 = (v[name]["ALL"] for name in lts.SCORED)
    assert (b0["n"], e1["n"], e2["n"]) == (3, 2, 1)
    assert v["E1 no activation after 14:45"]["skipped"] == {"after cut-off": 1}
    assert v["E1 no activation after 14:45"]["dropped_b0"]["ALL"]["n"] == 1
    assert v["E2 no activation after 12:30"]["dropped_b0"]["ALL"]["n"] == 2
    dropped = v["E1 no activation after 14:45"]["dropped_b0"]["ALL"]["total_net"]
    assert dropped < 0 and abs(b0["total_net"] - dropped - e1["total_net"]) <= 0.11   # a cut-off only removes trades
    buckets = report["b0_by_minutes_left"]
    assert (buckets[">= 180 min"]["n"], buckets["90-180 min"]["n"], buckets["< 90 min"]["n"]) == (1, 1, 1)

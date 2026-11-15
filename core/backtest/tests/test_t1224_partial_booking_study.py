"""T-1224: the shared study scoring (held-out counted, never run; Holm; paired differences) and the partial-booking
variants, on SIMULATED candidates (no replay cache, no Kite). The study reports; it never changes a live rule."""
from __future__ import annotations

import gzip
import json
from datetime import date, datetime, time, timedelta

from shared.contracts.option_contract import Contract
from shared.contracts.ideas_params import load_params
from shared.session import IST
from shared.contracts.bar import Bar
from option_charges import load_costs
from backtest.tools import partial_booking_study as pb
from backtest.tools import study_common
from backtest.tools import target_exit_study as tes

PARAMS = {**load_params()["option_levels"], "exits": load_params()["exits"], "ambiguous_bar_rule": load_params()["ambiguous_bar_rule"]}
COSTS = __import__('option_charges').costs_on_base(load_costs(), None)   # T-3132: arithmetic on a fixed percent, not about the measured table
CONTRACT = Contract("AXISBANK26OCT1240CE", 1, "AXISBANK", date(2026, 10, 27), 1240.0, "CE", 625)


def cand(day: date, closes: list[float]) -> tes.Candidate:
    start = datetime.combine(day, time(10, 1), IST)
    bars, prev = [], closes[0]
    for i, close in enumerate(closes):
        bars.append(Bar(start + timedelta(minutes=i), prev, max(prev, close), min(prev, close), close, 0))
        prev = close
    return tes.Candidate("REAL_OPTION", "AXISBANK", day, CONTRACT, 34.0, start - timedelta(minutes=11),
                         start - timedelta(minutes=1), 28.0, [36.0, 39.0, 42.0], 1245.0, 25.0, bars)


def write(path, cands) -> None:
    with gzip.open(path, "wt", encoding="utf-8") as handle:
        for c in cands:
            handle.write(json.dumps(c.to_json()) + "\n")


def test_holm_is_step_down_and_monotone():
    assert study_common.holm({"a": 0.01, "b": 0.04, "c": 0.03, "d": None}) == {"a": 0.03, "b": 0.06, "c": 0.06, "d": None}


def test_held_out_candidates_are_counted_but_never_run(tmp_path):
    days = [date(2026, 10, d) for d in (5, 6, 7, 8)]          # 4 sessions: the last one is held out (25 %)
    path = tmp_path / "c.jsonl.gz"
    write(path, [cand(d, [34, 35, 36.5, 37]) for d in days])
    seen = []
    result = study_common.run_layer(path, {"base": lambda c: seen.append(c.session) or "skip", "other": lambda c: "skip"})
    assert result["held_out"] == ["2026-10-08"] and result["held_out_candidates_not_run"] == 1
    assert date(2026, 10, 8) not in seen and len(seen) == 3


def test_half_at_t1_books_one_lot_at_t1_and_trailing_off_is_a_param_only():
    c = cand(date(2026, 10, 6), [34, 35, 36.5, 35, 33.9, 33])   # T1 36 hit, then back through cost
    fns = pb.variant_functions(PARAMS, COSTS)
    live, half = fns["B0 live rules"](c), fns["P1 half at T1, rest live"](c)
    assert live["net"] < half["net"]                             # the booked half keeps T1, the rest exits at cost
    assert pb.variant_params(PARAMS, pb.VARIANTS["R1 live without trailing"])["exits"]["trailing"]["mode"] == "off"
    assert PARAMS["exits"]["trailing"]["mode"] == "apply"        # the committed params are untouched
    assert pb.variant_params(PARAMS, pb.VARIANTS["P3 stop to cost after +0.5R"])["exits"]["stop_to_cost"]["enabled"] is True

"""T-3411: the pre-registered day-candle tuning grid as research library rows (backtest.tools.t3411_tuning_search). SIMULATED bars only."""
from __future__ import annotations

import math
from datetime import date, datetime, timedelta, timezone

from backtest import research_rules as rr
from backtest.core.data import Bar
from backtest.tools import t3411_tuning_search as tune

IST = timezone(timedelta(hours=5, minutes=30))


def wave(start: date, n: int) -> list:
    out, d = [], start
    while len(out) < n:
        if d.weekday() < 5:
            c = 100 + 8 * math.sin(len(out) / 6.0) + 0.02 * len(out)
            out.append(Bar(datetime(d.year, d.month, d.day, tzinfo=IST), c, c * 1.01, c * 0.99, c, 1000))
        d += timedelta(days=1)
    return out


def test_every_pre_registered_row_is_in_the_library_and_counts_the_whole_grid():
    registry = rr.load_registry()
    rows = {r["name"]: r for r in registry["rules"] if r["detector"].startswith(tune.MODULE + ":")}
    assert sorted(rows) == sorted(tune.SPECS) and len(rows) == 16
    assert all(r["status"] == rr.STATUS and r["timeframe"] == "day" for r in rows.values())
    for r in rows.values():
        tune.check_row(r)
    sets = sum(len(v) for v in tune.PREREG["sets"].values())
    assert sets == tune.PREREG["counts"]["parameter_sets"] == 97
    got = tune.total_tries(registry)
    assert got["development"] == sets * 2 * 2 * 3 * 4            # each set in an index and a stock row x sides x market types x holds
    assert got["forward"] == got["development"] // 4


def test_the_selection_run_stops_at_2021_and_scores_the_control_beside_it():
    bars = wave(date(2021, 1, 1), 400)
    inp = rr.RuleInput("NIFTY 50", bars, market_type=lambda d: "RANGE")
    events = tune.tune_rsi_index(inp)
    assert events and max(e["signal_day"] for e in events) <= "2021-12-31"
    assert {e["line"].split("|")[0] for e in events if e["reading"] != tune.COMPARE} <= set(tune.PREREG["sets"]["RSI"])
    control = [e for e in events if e["reading"] == tune.COMPARE]
    assert control and all(e["line"].startswith("control|") for e in control)
    forward = tune.tune_rsi_index(rr.RuleInput("NIFTY 50", bars, first_signal=date(2022, 1, 3), readings="primary",
                                                market_type=lambda d: "RANGE"))
    assert forward and min(e["signal_day"] for e in forward) >= "2022-01-03"
    assert all(e["reading"] == rr.PRIMARY for e in forward)    # no control and no neighbour hold forward


def test_the_symbol_holdout_is_stable_and_keeps_the_indexes():
    assert tune.tuned("NIFTY 50") and tune.tuned("NIFTY BANK")
    names = [f"S{i:03d}" for i in range(1000)]
    held = [n for n in names if not tune.tuned(n)]
    assert 0.25 < len(held) / len(names) < 0.35 and held == [n for n in names if not tune.tuned(n)]

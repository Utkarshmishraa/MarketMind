"""T-3423: the one adjusted reader of Kite's continuous futures day series (``Cache.continuous_futures``).

Old code: the reader returned the bars exactly as Kite stitched them (no ``adjusted`` argument): every monthly roll left a
basis jump in the series (NIFTY +0.34 % a roll, T-3411), a stock's futures bars kept their pre-split prices while its cash
bars were adjusted, and a stock's F&O exit / re-entry hole was bridged bar to bar. Now the default read is adjusted (ratio
back-adjusted against the cash day bars, split at holes) and the raw bars come only with ``adjusted=False``, labelled
"raw: carry-cost reads only".

Fixture data only: SIMULATED day bars in a temporary data root; no Kite, no network, no orders."""
from __future__ import annotations

import copy
from datetime import date, timedelta

import pytest

from backtest.core import continuous, load_config
from backtest.core import data as bt_data
from shared.contracts import kite_history


def config() -> dict:
    out = copy.deepcopy(load_config())
    out["data"]["storage"] = "gzip_yearly"
    return out


def weekdays(start: date, n: int) -> list[date]:
    out, d = [], start
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d += timedelta(days=1)
    return out


def row(day: date, close: float, volume: float = 1000.0) -> list:
    return [f"{day.isoformat()}T00:00:00+0530", close, close * 1.004, close * 0.996, close, volume, 5000]


def put(tmp_path, cash_name: str, cash: dict, fut_name: str, fut: dict, volume: dict | None = None):
    """Store SIMULATED cash day bars and a labelled continuous futures series; returns a Cache on the root."""
    cache = bt_data.Cache(tmp_path, config())
    bt_data.write_partitioned(cache.partition_dir("day", cash_name), [row(d, c) for d, c in sorted(cash.items())],
                              {"symbol": cash_name})
    bt_data.write_partitioned(cache.partition_dir(bt_data.CONTINUOUS_KIND, fut_name),
                              [row(d, c, (volume or {}).get(d, 1000.0)) for d, c in sorted(fut.items())],
                              {**kite_history.continuous_label(111, f"{fut_name}FUT"), "underlying": fut_name})
    return bt_data.Cache(tmp_path, config())


def cash_path(days: list[date], base: float = 20000.0) -> dict:
    return {d: base * (1 + 0.002 * ((i % 7) - 3)) * (1 + 0.0005 * i) for i, d in enumerate(days)}


def test_a_roll_jump_is_removed_and_the_raw_bars_stay_unchanged(tmp_path):
    days = weekdays(date(2024, 3, 4), 80)
    model = config()["engine"]["modelled"]
    expiries = [e for e in continuous.monthly_expiries("NIFTY", days[0], days[-1], model) if e < days[-1]]
    rolls = continuous.roll_days(days, expiries)                 # the repo's own calendar, never a fixed date here
    assert len(rolls) >= 2
    cash = cash_path(days)
    fut, basis = {}, 0.004
    for d in days:
        if d in rolls:
            basis += 0.005                                       # Kite switches to the next contract: +0.5 % basis jump
        fut[d] = cash[d] * (1 + basis)
    cache = put(tmp_path, "NIFTY 50", cash, "NIFTY", fut)

    raw = cache.continuous_futures("NIFTY", adjusted=False)
    assert [b.close for b in raw["bars"]] == pytest.approx([fut[d] for d in days], rel=1e-12)   # raw: exactly as stored
    assert raw["provenance"]["label"] == continuous.RAW_LABEL == "KITE_CONTINUOUS raw: carry-cost reads only"
    raw_steps = continuous.basis_steps(raw["bars"], cache.daily("NIFTY 50"))
    assert all(raw_steps[r] == pytest.approx(0.5, abs=0.01) for r in rolls)

    got = cache.continuous_futures("NIFTY")                      # old code: TypeError / raw jumps; now adjusted by default
    prov = got["provenance"]
    assert prov["label"] == "KITE_CONTINUOUS adjusted" and prov["method"].startswith("RATIO_BACK_ADJUSTED")
    assert prov["roll_reference"].startswith("SPOT_REFERENCED")                   # T-3411: no NSE dated contracts passed
    assert prov["series"] == "KITE_CONTINUOUS" and prov["adjustment"]["roll_steps"] == len(rolls)
    assert prov["adjustment"]["corporate_actions"] == [] and prov["adjustment"]["rolls_unmeasured"] == []
    steps = continuous.basis_steps(got["bars"], cache.daily("NIFTY 50"))
    assert max(abs(v) for v in steps.values()) < 1e-9            # no roll step left anywhere
    assert got["bars"][-1].close == raw["bars"][-1].close        # the newest bars stay as Kite gave them
    assert got["bars"][0].close > raw["bars"][0].close           # older bars raised by the later contracts' roll premium
    assert len(got["segments"]) == 1 and got["gaps"] == []


def test_a_split_is_removed_from_prices_and_volumes(tmp_path):
    days = weekdays(date(2017, 8, 1), 40)
    ex = days[25]                                                # a 1:1 bonus ex-date: cash bars (Kite) already adjusted
    cash = cash_path(days, 800.0)
    fut = {d: cash[d] * 1.004 * (2 if d < ex else 1) for d in days}
    dividend, spike = days[8], days[15]
    cash = {d: c * (0.94 if d >= dividend else 1) for d, c in cash.items()}   # ex-dividend: the cash falls, the futures not
    fut[spike] *= 1.08                                           # a one-day futures print that reverts next day
    volume = {d: 500.0 if d < ex else 1000.0 for d in days}
    cache = put(tmp_path, "XYZ", cash, "XYZ", fut, volume)

    got = cache.continuous_futures("XYZ")
    actions = got["provenance"]["adjustment"]["corporate_actions"]
    assert [a["day"] for a in actions] == [ex.isoformat()] and actions[0]["ratio"] == pytest.approx(0.5, rel=1e-6)
    steps = continuous.basis_steps(got["bars"], cache.daily("XYZ"))
    assert abs(steps[ex]) < 1e-6                                 # the -50 % futures jump is gone
    assert steps[dividend] == pytest.approx(100 / 94 * 1.004 * 100 - 100.4, abs=0.05)   # a dividend is not a split
    assert steps[spike] == pytest.approx(8 * 1.004 / 0.94, abs=0.05)   # nor is a spike that reverts
    assert {round(b.volume) for b in got["bars"]} == {1000}      # volumes before the ex-date in today's share count
    raw = cache.continuous_futures("XYZ", adjusted=False)
    assert raw["bars"][0].close == pytest.approx(fut[days[0]]) and raw["bars"][0].volume == 500.0


def test_an_fo_hole_is_kept_and_never_bridged(tmp_path):
    days = weekdays(date(2020, 6, 1), 120)
    cash = cash_path(days, 300.0)
    out_of_fo = set(days[40:80])                                 # 40 sessions out of F&O: an exit and a re-entry
    lost = days[100]                                             # one session Kite lost (19 May 2017 kind)
    fut = {d: cash[d] * 1.004 for d in days if d not in out_of_fo and d != lost}
    cache = put(tmp_path, "ABC", cash, "ABC", fut)

    got = cache.continuous_futures("ABC")
    holes = [g for g in got["gaps"] if g["hole"]]
    assert holes == [{"after": days[39].isoformat(), "resume": days[80].isoformat(), "missing_sessions": 40, "hole": True}]
    assert [g["missing_sessions"] for g in got["gaps"] if not g["hole"]] == [1]   # a lost day is listed, not a hole
    first, second = got["segments"]                              # old code: one bar list across the hole
    assert first[-1].session == days[39] and second[0].session == days[80]
    assert sum(len(s) for s in got["segments"]) == len(got["bars"]) == len(fut)  # no bar added, none bridged
    assert got["provenance"]["adjustment"]["hole_links"] == [days[80].isoformat()]
    raw = cache.continuous_futures("ABC", adjusted=False)
    assert len(raw["segments"]) == 2                             # the raw read is split at the hole too


def test_without_a_cash_series_the_adjusted_read_fails_closed(tmp_path):
    days = weekdays(date(2026, 8, 12), 30)
    cache = bt_data.Cache(tmp_path, config())
    bt_data.write_partitioned(cache.partition_dir(bt_data.CONTINUOUS_KIND, "NIFTYFPI"),
                              [row(d, 100.0 + i) for i, d in enumerate(days)],
                              {**kite_history.continuous_label(7), "underlying": "NIFTYFPI"})
    cache = bt_data.Cache(tmp_path, config())
    got = cache.continuous_futures("NIFTYFPI")
    assert got["bars"] == [] and "no cash day series NIFTY FPI 150" in got["provenance"]["unavailable"]
    assert len(cache.continuous_futures("NIFTYFPI", adjusted=False)["bars"]) == 30

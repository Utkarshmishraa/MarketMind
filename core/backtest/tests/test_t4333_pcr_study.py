"""T-4333 PCR study on a small hand-built F&O end-of-day store (answers worked out in the comments). Pins: the three PCR measures from stored
open interest and contracts (every expiry, volume, the nearest expiry only); PCR of day D is known at the close of D and the outcome starts at the OPEN of
D+1 (a bar before D+1 never enters); the signals (bands, k-day changes, crosses, 250-day extremes) fire on the stated rule only; SUPPORT and CONTRARIAN are
the same days with the position reversed; the excess over the unconditional drift; nothing after 24 Apr 2024 is read; the correction and the verdicts."""
from __future__ import annotations

import sqlite3
from datetime import date, timedelta
from types import SimpleNamespace

import numpy as np
import pytest

from backtest.research import pcr_study as ps


def _db(rows):
    db = sqlite3.connect(":memory:")
    db.execute("CREATE TABLE fo_eod (trade_date TEXT, symbol TEXT, instrument TEXT, expiry TEXT, strike REAL, option_type TEXT, open_interest INTEGER, contracts INTEGER)")
    db.executemany("INSERT INTO fo_eod VALUES (?,?,?,?,?,?,?,?)", rows)
    return db


def test_the_three_pcr_measures_from_stored_oi_and_contracts():
    d = "2023-03-01"
    rows = [(d, "NIFTY", "OPTIDX", "2023-03-02", 100, "CE", 100, 10), (d, "NIFTY", "OPTIDX", "2023-03-02", 100, "PE", 120, 30),
            (d, "NIFTY", "OPTIDX", "2023-03-30", 100, "CE", 300, 50), (d, "NIFTY", "OPTIDX", "2023-03-30", 100, "PE", 180, 20),
            (d, "NIFTY", "FUTIDX", "2023-03-30", 0, "XX", 999, 999), (d, "BANKNIFTY", "OPTIDX", "2023-03-02", 100, "CE", 1, 1)]
    got = ps.pcr_series(_db(rows), "NIFTY")[d]
    assert got["oi"] == pytest.approx((120 + 180) / (100 + 300))              # 300 / 400 = 0.75: every expiry
    assert got["volume"] == pytest.approx((30 + 20) / (10 + 50))              # 50 / 60
    assert got["oi_near"] == pytest.approx(120 / 100)                         # the nearest expiry (2 Mar) only
    assert ps.pcr_series(_db([]), "NIFTY") == {}


def test_a_date_after_the_confirmation_window_is_never_read():
    rows = [("2024-04-24", "NIFTY", "OPTIDX", "2024-05-30", 1, "CE", 10, 1), ("2024-04-24", "NIFTY", "OPTIDX", "2024-05-30", 1, "PE", 12, 1),
            ("2024-04-25", "NIFTY", "OPTIDX", "2024-05-30", 1, "CE", 10, 1), ("2024-04-25", "NIFTY", "OPTIDX", "2024-05-30", 1, "PE", 99, 1)]
    assert sorted(ps.pcr_series(_db(rows), "NIFTY")) == ["2024-04-24"]


def _bars(first: date, n: int, opens, closes):
    out, d = [], first
    while len(out) < n:
        if d.weekday() < 5:
            i = len(out)
            out.append(SimpleNamespace(session=d, open=opens[i], close=closes[i]))
        d += timedelta(days=1)
    return out


def test_the_outcome_starts_at_the_open_of_the_next_session_never_before():
    bars = _bars(date(2023, 3, 1), 6, [100, 110, 120, 130, 140, 150], [105, 115, 125, 135, 145, 155])
    days = [b.session.isoformat() for b in bars]
    got = ps.moves(bars, [days[0]])[days[0]]
    assert got[1] == pytest.approx((115 / 110 - 1) * 100)                       # D+1 open 110 to D+1 close 115, not D's close 105
    assert got[3] == pytest.approx((135 / 110 - 1) * 100)                       # D+1 open 110 to D+3 close 135
    assert days[-1] not in ps.moves(bars, [days[-1]])                           # no later session: no outcome


def test_each_signal_fires_on_its_stated_rule_only():
    days = [(date(2023, 1, 2) + timedelta(days=i)).isoformat() for i in range(8)]
    vals = [1.0, 1.1, 1.25, 1.19, 0.79, 0.85, 0.85, 1.30]
    series = dict(zip(days, vals))
    got = ps.signals(series, days)
    assert set(got["level>=1.2"]) == {days[2], days[7]} and all(v == 1 for v in got["level>=1.2"].values())
    assert set(got["level<=0.8"]) == {days[4]} and got["level<=0.8"][days[4]] == -1
    assert got["cross_down_1.2"] == {days[3]: -1}                                # 1.25 -> 1.19
    assert got["cross_down_0.8"] == {days[4]: -1}                                # 0.85 is not below; 1.19 -> 0.79 crosses 0.8 down
    assert got["cross_up_1.2"] == {days[2]: +1, days[7]: +1}                     # 1.1 -> 1.25 and 0.85 -> 1.30
    assert got["cross_up_0.8"] == {days[5]: +1}                                  # 0.79 -> 0.85
    assert days[2] in got["rising_1d"] and days[3] not in got["rising_1d"]       # +13.6 % rising; -4.8 % is under the 5 % bar
    assert days[4] in got["falling_1d"] and days[3] not in got["falling_1d"]
    assert "top_10pct_of_250d" not in got                                        # fewer than 100 earlier days: no extreme is called


def test_the_extreme_needs_a_long_enough_history_and_is_causal():
    days = [(date(2020, 1, 1) + timedelta(days=i)).isoformat() for i in range(150)]
    vals = list(np.linspace(1.0, 1.2, 149)) + [2.0]
    got = ps.signals(dict(zip(days, vals)), days)
    assert got["top_10pct_of_250d"] == {days[-1]: +1} or days[-1] in got["top_10pct_of_250d"]
    again = ps.signals(dict(zip(days[:120], vals[:120])), days[:120])             # a shorter history gives the same earlier decisions
    assert {d: v for d, v in got.get("top_10pct_of_250d", {}).items() if d in again.get("top_10pct_of_250d", {})} == again.get("top_10pct_of_250d", {})


def test_support_and_contrarian_are_the_same_days_with_the_position_reversed_and_drift_is_taken_out():
    # a rising index (+0.5 % a day, always): a long signal rides the drift: positive gross, zero excess; the contrarian one loses
    n = 800
    opens = [100.0 * 1.005 ** i for i in range(n)]
    closes = [o * 1.005 for o in opens]
    bars = _bars(date(2021, 1, 4), n, opens, closes)
    days = [b.session.isoformat() for b in bars]
    pcr = {d: {"oi": 1.3 if i % 2 == 0 else 1.0, "volume": 1.0, "oi_near": 1.0} for i, d in enumerate(days)}
    rows = ps.analyse("NIFTY", pcr, bars, lambda d: 0.02)
    mine = {(r["measure"], r["rule"], r["reading"], r["horizon_days"]): r for r in rows}
    sup = mine[("oi", "level>=1.2", "SUPPORT", 1)]
    con = mine[("oi", "level>=1.2", "CONTRARIAN", 1)]
    assert sup["selection"]["n"] == con["selection"]["n"] > 30
    assert sup["selection"]["mean_gross"] == pytest.approx(-con["selection"]["mean_gross"]) and sup["selection"]["mean_gross"] > 0.4
    assert sup["selection"]["mean_net"] == pytest.approx(sup["selection"]["mean_gross"] - 0.02)
    assert sup["selection"]["mean_excess"] == pytest.approx(0.0, abs=1e-9) and con["selection"]["mean_excess"] == pytest.approx(0.0, abs=1e-9)
    verdict = ps.judge(rows)
    assert verdict["positive"] == 0 and sup["verdict"] == "NO EDGE", "riding the drift is not an edge"


def test_a_real_excess_in_both_windows_that_passes_the_correction_is_positive_and_one_that_does_not_is_only_promising():
    rng = np.random.default_rng(5)
    n = 1400
    base = rng.normal(0.0, 0.8, n)
    pcr, opens, closes = {}, [], []
    bars_dates = _bars(date(2019, 1, 1), n, [100.0] * n, [100.0] * n)
    for i, b in enumerate(bars_dates):
        high = i % 4 == 0
        pcr[b.session.isoformat()] = {"oi": 1.4 if high else 1.0, "volume": 1.0, "oi_near": 1.0}
        prev_high = (i - 1) % 4 == 0 and i > 0
        move = base[i] + (0.9 if prev_high else 0.0)       # the day after a high-PCR close rises 0.9 % more
        opens.append(100.0)
        closes.append(100.0 * (1 + move / 100))
    bars = _bars(date(2019, 1, 1), n, opens, closes)
    rows = ps.analyse("NIFTY", pcr, bars, lambda d: 0.02)
    target = next(r for r in rows if (r["measure"], r["rule"], r["reading"], r["horizon_days"]) == ("oi", "level>=1.2", "SUPPORT", 1))
    assert target["selection"]["mean_excess"] > 0.3 and target["confirmation"]["mean_excess"] > 0.3
    verdict = ps.judge(rows)
    assert target["verdict"] == "POSITIVE" and verdict["positive"] >= 1 and verdict["tries"] == len(rows)


def test_the_tries_are_every_measure_rule_reading_and_horizon_of_every_index():
    assert len(ps._rule_names()) == 14
    assert len(ps.MEASURES) * len(ps._rule_names()) * 2 * len(ps.HORIZONS) == 168


def test_newey_west_t_and_the_one_sided_p():
    x = np.array([1.0, 2.0, 3.0, 2.0, 1.5] * 12)
    assert ps.nw_t(x, 1) > 3 and ps.nw_t(x[:10], 1) is None
    assert ps.one_sided_p(0.0) == pytest.approx(0.5) and ps.one_sided_p(None) is None and ps.one_sided_p(3.0) < 0.002

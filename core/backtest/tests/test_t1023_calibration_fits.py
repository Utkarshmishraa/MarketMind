"""T-1023 step 2: the calibration-fit tool (backtest.tools.calibration_fits) on fixed synthetic data."""
from __future__ import annotations

import gzip
import json
import sqlite3
from datetime import date, datetime, timedelta

import numpy as np
import pytest

from backtest.tools import calibration_fits as cf


def test_half_spread_and_unusable_quotes():
    assert cf.half_spread_pct(99.0, 101.0) == pytest.approx(1.0)
    assert cf.half_spread_pct(None, 101.0) is None
    assert cf.half_spread_pct(0.0, 1.0) is None          # no bid
    assert cf.half_spread_pct(2.0, 2.0) is None          # crossed / locked
    assert cf.half_spread_pct(0.4, 0.6) is None          # mid below Rs 1


def test_moneyness_and_classes():
    assert cf.moneyness("CE", 105.0, 100.0) > 0           # OTM call
    assert cf.moneyness("PE", 105.0, 100.0) < 0           # ITM put
    assert cf.slip_class(0.0, 7) == "SLIP_INDEX_ATM"
    assert cf.slip_class(0.03, 7) == "SLIP_INDEX_OTM"
    assert cf.slip_class(-0.03, 7) is None                 # ITM is not a fitted class
    assert cf.slip_class(0.08, 7) is None                  # deep OTM
    assert cf.slip_class(0.03, 1) == "SLIP_INDEX_NEAR_EXPIRY"
    assert cf.slip_class(0.0, 0) == "SLIP_INDEX_NEAR_EXPIRY"


def test_quote_window_is_the_preregistered_minutes_on_the_recorded_sessions():
    from datetime import time
    for d in (date(2026, 10, 15), date(2026, 11, 5)):
        assert cf.quote_window(d) == (time(9, 20), time(15, 10))


def test_abs_loss_minimiser_is_the_median():
    vals = [0.2, 0.3, 0.3, 0.4, 2.5]
    row = cf.abs_loss_row(vals)
    assert cf.SLIP_GRID[int(np.argmin(row))] == pytest.approx(0.3)


def test_volume_stats_recover_the_exponent_and_reject_incomplete_sessions():
    mins, n = 375, 75
    shares = (np.arange(0, n + 1) * 5 / mins) ** 0.55
    vols = np.diff(shares) * 1e6
    st = cf.volume_session_stats(vols, mins)
    row = cf.sq_loss_row(st)
    assert cf.VOL_GRID[int(np.argmin(row))] == pytest.approx(0.55)
    assert cf.volume_session_stats(vols[:-1], mins) is None    # a missing bar
    assert cf.volume_session_stats(np.zeros(n), mins) is None  # no volume


def test_old_behaviour_exponent_is_what_expected_volume_share_uses():
    from ideas.ideas.equity import expected_volume_share, VOLUME_PACE_EXPONENT_DEFAULT
    assert VOLUME_PACE_EXPONENT_DEFAULT == cf.VOL_CURRENT
    assert expected_volume_share(60, 0.7, 360) == pytest.approx((60 / 360) ** 0.7)


def test_holm_step_down():
    out = cf.holm({"a": 0.001, "b": 0.03, "c": 0.04})
    assert out["a"][1] and not out["b"][1] and not out["c"][1]     # 0.03 > 0.05/2; c stops after b although 0.04 < 0.05
    assert out["c"][0] >= out["b"][0] >= out["a"][0]


def test_decide_needs_all_three_conditions():
    assert cf.decide(0.1, 0.2, (0.3, 0.4), 0.5, True) == "RECOMMENDED"
    assert cf.decide(0.1, 0.2, (0.3, 0.6), 0.5, True) == "KEEP_CURRENT"   # interval holds the current value
    assert cf.decide(0.3, 0.2, (0.3, 0.4), 0.5, True) == "KEEP_CURRENT"   # holdout worse
    assert cf.decide(0.1, 0.2, (0.3, 0.4), 0.5, False) == "KEEP_CURRENT"  # Holm not passed


def test_recost_rescales_slippage_with_a_tick_floor():
    row = {"slippage_rupees": 241.65, "net_rupees": -2269.25, "quantity": 500, "symbol": "360ONE", "strike": 1080.0}
    assert cf.recost_net(row, 0.9) == pytest.approx(-2269.25)
    assert cf.recost_net(row, 0.45) == pytest.approx(-2269.25 + 241.65 / 2)
    assert cf.recost_net(row, 0.0) == pytest.approx(-2269.25 + 241.65 - 2 * 0.05 * 500)


def _fixture(root, n_sessions=10):
    days = []
    d = date(2025, 3, 3)
    while len(days) < n_sessions:
        if d.weekday() < 5:
            days.append(d)
        d += timedelta(days=1)
    ins = root / "insight-data-state" / "data"
    ins.mkdir(parents=True)
    con = sqlite3.connect(ins / "quotes.db")
    con.execute("create table chain_snapshots (id integer primary key, captured_at text, symbol text, expiry text, "
                "source text, spot real)")
    con.execute("create table chain_rows (snapshot_id integer, strike real, side text, bid real, ask real)")
    sid = 0
    for day in days:
        for minute in ("09:15", "10:00", "10:01", "12:30"):
            sid += 1
            con.execute("insert into chain_snapshots values (?,?,?,?,?,?)",
                        (sid, f"{day}T{minute}:00+05:30", "NIFTY", str(day + timedelta(days=7)), "KITE_LIVE", 100.0))
            con.execute("insert into chain_rows values (?,?,?,?,?)", (sid, 100.0, "CE", 99.7, 100.3))   # 0.3 % ATM
            con.execute("insert into chain_rows values (?,?,?,?,?)", (sid, 103.0, "CE", 9.8, 10.2))     # 2 % OTM
    con.commit()
    con.close()
    cache = root / "replay-data" / "data" / "backtest" / "5minute"
    shares = (np.arange(0, 76) * 5 / 375) ** 0.6
    vols = np.diff(shares) * 1e6
    for sym, scale in (("AAA", 1), ("BBB", 10), ("CCC", 100)):
        candles = []
        for day in days:
            t = datetime(day.year, day.month, day.day, 9, 15)
            for v in vols:
                candles.append([t.strftime("%Y-%m-%dT%H:%M:00+0530"), 10, 10, 10, 10, round(float(v) * scale)])
                t += timedelta(minutes=5)
        (cache / sym).mkdir(parents=True)
        with gzip.open(cache / sym / "2025.json.gz", "wt", encoding="utf-8") as fh:
            json.dump({"year": 2025, "candles": candles}, fh)
    (cache / "NIFTY_50").mkdir()
    with gzip.open(cache / "NIFTY_50" / "2025.json.gz", "wt", encoding="utf-8") as fh:
        json.dump({"year": 2025, "candles": [[f"{days[0]}T09:15:00+0530", 1, 1, 1, 1, 0]]}, fh)
    trades = cache.parent / "trades.jsonl"
    trades.write_text(json.dumps({"layer": "REAL_OPTION", "family": "STAGED_BREAKOUT", "symbol": "AAA", "strike": 1000,
                                  "quantity": 100, "slippage_rupees": 90.0, "net_rupees": -500.0}) + "\n",
                      encoding="utf-8")
    return days


def test_run_fits_reads_holdout_once_and_refuses_a_second_read(tmp_path):
    _fixture(tmp_path / "data")
    quotes = tmp_path / "data" / "insight-data-state" / "data" / "quotes.db"
    prereg = tmp_path / "prereg.json"
    prereg.write_text('{"id": "fixture"}', encoding="utf-8")
    out = tmp_path / "out"
    rep = cf.run(tmp_path / "data", quotes, out, prereg=prereg, log=lambda *_: None)
    atm, otm, vol = rep["fits"]["SLIP_INDEX_ATM"], rep["fits"]["SLIP_INDEX_OTM"], rep["fits"]["VOL_STOCK_ALL"]
    assert atm["fitted"] == pytest.approx(0.3) and otm["fitted"] == pytest.approx(2.0)
    assert vol["fitted"] == pytest.approx(0.6)
    assert rep["fits"]["SLIP_INDEX_NEAR_EXPIRY"]["status"] == "NOT_FITTED"
    assert any("index 5-minute bars" in g for g in rep["data_gaps"])
    assert "holdout" in atm and atm["holdout"]["error_fit"] < atm["holdout"]["error_current"]
    assert (out / "development.json").is_file()
    assert rep["recost"]["rows"]["REAL_OPTION|ALL"]["charged_0.9"] == -500
    assert rep["recost"]["rows"]["REAL_OPTION|ALL"]["costs_yaml_0.5"] == round(-500 + 90 - 50)
    with pytest.raises(SystemExit):
        cf.run(tmp_path / "data", quotes, tmp_path / "out2", prereg=prereg, log=lambda *_: None)

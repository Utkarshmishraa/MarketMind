"""T-1023 step 2: the calibration-fit tool (backtest.tools.calibration_fits) on fixed synthetic data."""
from __future__ import annotations

import gzip
import json
import sqlite3
from datetime import date, datetime, timedelta

import numpy as np
import pytest

from backtest.tools import calibration_fits as cf
from quote_tape import QuoteTape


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
    # T-3010 (owner decision 6 Nov 2026): the default is now the fitted 0.87; the study's baseline stays the 0.7 it
    # was pre-registered against (VOL_CURRENT is the comparison value of that run, not the live default)
    assert cf.VOL_CURRENT == 0.7 and VOLUME_PACE_EXPONENT_DEFAULT == 0.87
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
    assert not any("none recorded" in g for g in rep["data_gaps"])        # T-2999: they are, on the quote tape
    assert "holdout" in atm and atm["holdout"]["error_fit"] < atm["holdout"]["error_current"]
    assert (out / "development.json").is_file()
    assert rep["recost"]["rows"]["REAL_OPTION|ALL"]["charged_0.9"] == -500
    assert rep["recost"]["rows"]["REAL_OPTION|ALL"]["costs_yaml_0.5"] == round(-500 + 90 - 50)
    with pytest.raises(SystemExit):
        cf.run(tmp_path / "data", quotes, tmp_path / "out2", prereg=prereg, log=lambda *_: None)


# ---------------------------------------------------------------- fits #3-#5 (second pre-registration)

def _tape_line(ts, tsym, bid, ask, oi=50_000, lot=50, strike=100.0, source="KITE_WS_LIVE"):
    return json.dumps({"r": ts, "q": {"source": source, "tradingsymbol": tsym, "lot_size": lot, "strike": strike,
                                      "leg": {"bidprice": bid, "askPrice": ask, "openInterest": oi}}})


def _costs():
    import option_charges
    return option_charges.costs_on_base(option_charges.load_costs(), None)


def test_t2999_a_stock_option_quote_on_the_tape_gives_a_measurable_spread(tmp_path):
    """The writer (quote_tape, market-data and the liquidity gate) and the reader T-3014 fits on agree on the fields."""
    tape = QuoteTape(tmp_path)
    body = {"source": "KITE_WS_LIVE", "tradingsymbol": "ABC26NOV100CE", "strike": 100, "lot_size": 500,
            "timestamp": "2026-11-05T10:00:00+05:30",
            "leg": {"lastPrice": 10.0, "bidprice": 9.9, "askPrice": 10.1, "openInterest": 250000}}
    assert tape.record(body, datetime.fromisoformat("2026-11-05T10:00:01+05:30")) is True
    assert tape.record(body, datetime.fromisoformat("2026-11-05T10:00:02+05:30")) is False   # unchanged: no new line
    quotes = cf.tape_day(tmp_path, "2026-11-05")["ABC26NOV100CE"]
    assert len(quotes) == 1 and quotes[0]["index"] is False
    assert cf.half_spread_pct(quotes[0]["bid"], quotes[0]["ask"]) == pytest.approx(1.0)


def test_tape_quote_keeps_live_kite_only():
    q = cf.tape_quote(_tape_line("2026-11-05T10:00:01+05:30", "ABC26NOV100CE", 9.9, 10.1))
    assert q["tsym"] == "ABC26NOV100CE" and q["bid"] == 9.9 and q["ts"] == datetime(2026, 11, 5, 10, 0, 1)
    assert not q["index"]
    assert cf.tape_quote(_tape_line("2026-11-05T10:00:01+05:30", "X", 1, 2, source="DEMO")) is None
    assert cf.tape_quote("not json") is None


def test_liquidity_features_and_bad_fill():
    f = cf.liquidity_features({"bid": 9.9, "ask": 10.1, "oi": 50_000, "lot": 50, "strike": 100.0, "index": False})
    assert f["spread_pct"] == pytest.approx(2.0) and f["oi_lots"] == pytest.approx(1000)
    assert f["ticks"] == pytest.approx(1000)                     # Rs 10 / 0.01 tick (strike below 250)
    assert cf.liquidity_features({"bid": 0, "ask": 1.0}) is None
    assert not cf.bad_fill({"bid": 9.95, "ask": 10.05})          # half-spread 0.5 % <= 1.5 x 0.5 %
    assert cf.bad_fill({"bid": 9.8, "ask": 10.2})                # 2 % > 0.75 %
    assert cf.bad_fill({"bid": 0.0, "ask": 10.2})                # one-sided book


def test_cut_loss_row_counts_misclassifications():
    vals, bads = [0.5, 1.0, 2.0, 4.0, None], [False, False, True, True, True]
    row = cf.cut_loss_row(vals, bads, np.array([0.25, 1.0, 1.5, 3.0, 5.0]), "max")
    assert list(row) == [2, 0, 0, 1, 2]                          # a missing value predicts bad (right here)
    row = cf.cut_loss_row([10, 600, None], [True, False, True], np.array([0.0, 500.0]), "min")
    assert list(row) == [1, 0]


def test_take_loss_row_is_minus_the_taken_net():
    row = cf.take_loss_row([1.0, 3.0, 8.0], [0.5, -1.0, 2.0], np.array([0.0, 2.0, 5.0, 10.0]))
    assert list(row) == pytest.approx([0.0, -0.5, 0.5, -1.5])


def test_idea_net_r_buys_at_the_ask_after_costs():
    idea = {"entry_price": 100.0, "risk_points": 20.0, "realised_r": 1.0, "exit_price": 120.0}
    q = {"ask": 105.0, "lot": 50.0, "strike": 500.0, "index": False}
    out = cf.idea_net_r(idea, q, _costs())
    assert out["chase_pct"] == pytest.approx(5.0)
    assert 0.5 < out["net_r"] < 1.0 - 5.0 / 20.0                 # the chase, then exit slippage and charges come off
    assert cf.idea_net_r({**idea, "risk_points": 0}, q, _costs()) is None


def test_nearest_quote_within_60_seconds():
    t = datetime(2026, 11, 5, 10, 0, 0)
    quotes = [{"ts": t - timedelta(seconds=90), "bid": 1.0, "ask": 1.1},
              {"ts": t + timedelta(seconds=20), "bid": 1.0, "ask": 1.2},
              {"ts": t + timedelta(seconds=5), "bid": 0.0, "ask": 1.2}]   # nearer but one-sided
    assert cf.nearest_quote(quotes, t)["ask"] == 1.2
    assert cf.nearest_quote(quotes[:1], t) is None


def test_decide_2_insufficient_below_the_minimum_sessions():
    assert cf.decide_2(13, 40, 0.1, 0.2, (0.3, 0.4), 0.5, True) == "INSUFFICIENT"
    assert cf.decide_2(40, 40, 0.1, 0.2, (0.3, 0.4), 0.5, True) == "RECOMMENDED"
    assert cf.min_sessions() == 40


def test_old_behaviour_current_values_are_the_config_values():
    import yaml
    ideas = yaml.safe_load((cf.CORE / "config" / "ideas.yaml").read_text(encoding="utf-8"))
    risk = yaml.safe_load((cf.CORE / "config" / "risk.yaml").read_text(encoding="utf-8"))
    sl = ideas["strike_liquidity"]
    assert cf.LIQ_CURRENT == {"LIQ_MAX_SPREAD": sl["max_spread_pct"], "LIQ_MIN_OI_LOTS": sl["min_oi_lots"],
                              "LIQ_MIN_PREMIUM_TICKS": sl["min_premium_ticks"]}
    assert cf.AGE_CURRENT == ideas["monitoring"]["max_entry_age_minutes"]
    assert cf.CHASE_CURRENT == risk["entry"]["max_premium_chase_percent"]


def _fixture_2(root, n_sessions=8):
    days, d = [], date(2026, 10, 15)
    while len(days) < n_sessions:
        if d.weekday() < 5:
            days.append(d)
        d += timedelta(days=1)
    live = root / "replay-data" / "data" / "live_sessions"
    st = root / "orchestrator-state" / "data"
    st.mkdir(parents=True)
    con = sqlite3.connect(st / "ideas-copy.sqlite3")
    con.execute("create table idea_outcomes (idea_id text, mode text, session text, family text, tradingsymbol text, "
                "entry_detected_at text, entry_latency_s real, entry_price real, risk_points real, realised_r real, "
                "exit_price real)")
    for n, day in enumerate(days):
        (live / day.isoformat()).mkdir(parents=True)
        lines = []
        base = datetime(day.year, day.month, day.day, 9, 15, 2)
        for minute in range(360):
            stamp = (base + timedelta(minutes=minute)).isoformat() + "+05:30"
            lines.append(_tape_line(stamp, "TIGHT26NOV500CE", 99.9, 100.1, oi=100_000, strike=500.0))
            lines.append(_tape_line(stamp, "WIDE26NOV500CE", 95.0, 105.0, oi=1_000, strike=500.0))
        (live / day.isoformat() / "desk_quotes.ndjson").write_text("\n".join(lines), encoding="utf-8")
        for k, (age_s, rr) in enumerate([(30, 1.0), (60, 0.8), (1200, -1.0), (1500, -1.0)]):
            det_utc = datetime(day.year, day.month, day.day, 4, 30) + timedelta(minutes=k * 30)   # 10:00 IST on
            con.execute("insert into idea_outcomes values (?, 'LIVE', ?, 'STAGED_BREAKOUT', 'TIGHT26NOV500CE', ?, ?, "
                        "100.0, 20.0, ?, ?)",
                        (f"{n}-{k}", day.isoformat(), det_utc.isoformat() + "+00:00", age_s, rr, 100.0 + rr * 20.0))
    con.commit()
    con.close()


def test_run_2_end_to_end_on_fixed_data_reads_the_holdout_once(tmp_path):
    _fixture_2(tmp_path / "data")
    prereg = tmp_path / "prereg.json"
    prereg.write_text('{"id": "fixture 2"}', encoding="utf-8")
    ideas_db = tmp_path / "data" / "orchestrator-state" / "data" / "ideas-copy.sqlite3"
    rep = cf.run_2(tmp_path / "data", ideas_db, tmp_path / "out", prereg=prereg, log=lambda *_: None)
    assert rep["data"]["ideas_priced"] == 32
    assert 0.25 <= rep["fits"]["LIQ_MAX_SPREAD"]["fitted"] < 10.0  # TIGHT (0.2 %) good, WIDE (10 %) bad
    assert rep["fits"]["LIQ_MIN_OI_LOTS"]["fitted"] > 20            # WIDE holds 20 lots
    assert rep["fits"]["ENTRY_MAX_AGE_MIN"]["fitted"] < 20          # the 20- and 25-minute-old ideas lose
    assert all(f["decision"] == "INSUFFICIENT" for f in rep["fits"].values())   # 8 sessions < 40
    assert (tmp_path / "out" / "development.json").is_file()
    with pytest.raises(SystemExit):
        cf.run_2(tmp_path / "data", ideas_db, tmp_path / "out2", prereg=prereg, log=lambda *_: None)

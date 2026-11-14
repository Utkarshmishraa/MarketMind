"""T-3603: the T-3449 F&O end-of-day store reaches the research library (``RuleInput.fo_eod``, row param ``fo_eod``) cut to development
sessions (a holdout row raises HoldoutReadError, the store's development files are in bars_digest), and ECON_IV_PCTL_OPTION_BUY runs on
real option closes. Synthetic chains priced by Black-76 on the real session calendar. Fails on the old code: neither Store.chain,
RuleInput.fo_eod nor the IV-percentile detector existed and the row was UNAVAILABLE.
"""
from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

import shared.session
from backtest import research_rules as rr
from backtest.tools import economic_hypotheses as eh
from backtest.tools.fo_bhavcopy import ChainRow, Store
from shared.contracts.option_facts import black76_price

SCHEDULE = shared.session.load()
RATE = 0.06
F = 10000.0
P = eh.RULES["iv_percentile"].primary


def sessions(first: date, last: date) -> list[date]:
    out, d = [], first
    while d <= last:
        if SCHEDULE.is_trading_day(d):
            out.append(d)
        d += timedelta(days=1)
    return out


def chain(day: date, expiry: date, vol: float, contracts: int = 500) -> list[ChainRow]:
    years = (expiry - day).days / 365.0
    rows = [ChainRow(expiry.isoformat(), 0.0, "XX", F, F, 1000, 10, F)]
    for k in (9900.0, 10000.0, 10100.0):
        for side in ("CE", "PE"):
            rows.append(ChainRow(expiry.isoformat(), k, side, round(black76_price(F, k, years, vol, RATE, side), 2), None, contracts, 10, F))
    return rows


@pytest.fixture(autouse=True)
def _rate(monkeypatch):
    monkeypatch.setattr(eh, "_rate", lambda: RATE)


def test_iv_pctl_lines_by_the_atm_iv_percentile_on_real_closes():
    ds = sessions(date(2019, 1, 1), date(2019, 2, 15))
    expiry = date(2019, 3, 28)
    vol = {d: 0.14 + 0.0005 * i for i, d in enumerate(ds)}           # rising: each day's IV is the year's highest -> "other"
    low_day = ds[20]
    vol[low_day] = 0.10                                                # under every IV before it -> percentile 0 -> "low"
    fo = {d: chain(d, expiry, vol[d]) for d in ds}
    x = rr.RuleInput("NIFTY 50", [], schedule=SCHEDULE, fo_eod=fo)
    p = {**P, "min_history": 5}
    got = eh.iv_percentile(x, p, rr.PRIMARY)
    first = {e["signal_day"] for e in got}
    assert min(first) == ds[5].isoformat()                             # min_history IVs before the first trade
    lines = {(e["signal_day"], e["line"]) for e in got}
    assert (low_day.isoformat(), "low|CE") in lines and (low_day.isoformat(), "low|PE") in lines
    assert {line for d, line in lines if d != low_day.isoformat()} == {"other|CE", "other|PE"}
    ev = next(e for e in got if e["signal_day"] == low_day.isoformat() and e["line"] == "low|CE")
    exit_day = ds[23]                                                  # hold_sessions 3 by the session calendar
    entry = next(r.close for r in fo[low_day] if r.strike == 10000.0 and r.option_type == "CE")
    out = next(r.close for r in fo[exit_day] if r.strike == 10000.0 and r.option_type == "CE")
    assert ev["outcome"] == "CLOSE" and ev["held_sessions"] == P["hold_sessions"] and ev["side"] == 1
    assert ev["gross_pct"] == pytest.approx((out - entry) / F * 100)
    assert ev["entry_price"] == F
    tail = [e for e in got if e["signal_day"] > ds[-4].isoformat()]
    assert tail and all(e["outcome"] == "OPEN" and e["gross_pct"] is None for e in tail)   # exit after the data: open
    assert all(line in {x for x, _ in eh.DETECTORS["rule_iv_percentile"].tries} for _, line in lines)


def test_iv_pctl_needs_both_legs_liquid_and_an_exit_print():
    ds = sessions(date(2019, 1, 1), date(2019, 1, 31))
    expiry = date(2019, 3, 28)
    fo = {d: chain(d, expiry, 0.14 + 0.0005 * i) for i, d in enumerate(ds)}
    thin = {d: chain(d, expiry, 0.15, contracts=3) for d in ds}           # under fo_iv.MIN_CONTRACTS: no ATM strike
    p = {**P, "min_history": 5}
    assert eh.iv_percentile(rr.RuleInput("NIFTY 50", [], schedule=SCHEDULE, fo_eod=thin), p, rr.PRIMARY) == []
    no_print = dict(fo)
    no_print[ds[13]] = [r._replace(contracts=0) for r in fo[ds[13]]]     # the exit day of ds[10] printed no trade
    got = eh.iv_percentile(rr.RuleInput("NIFTY 50", [], schedule=SCHEDULE, fo_eod=no_print), p, rr.PRIMARY)
    assert not any(e["signal_day"] == ds[10].isoformat() for e in got)
    assert eh.iv_percentile(rr.RuleInput("AAA", [], schedule=SCHEDULE, fo_eod=fo), p, rr.PRIMARY) == []   # index options only


def test_iv_pctl_contract_is_the_nearest_futures_listed_expiry_after_the_exit():
    d = sessions(date(2019, 1, 21), date(2019, 1, 21))[0]
    rows = chain(d, date(2019, 1, 23), 0.15) + chain(d, date(2019, 2, 28), 0.20)   # 23 Jan expires inside the 3-session hold
    x = rr.RuleInput("NIFTY 50", [], schedule=SCHEDULE, fo_eod={d: rows})
    expiry, strike, fwd, legs, iv = eh._atm(x, d, eh._sessions_after(SCHEDULE, d, 3), RATE)
    assert (expiry, strike, fwd) == ("2019-02-28", 10000.0, F) and iv == pytest.approx(0.20, abs=1e-3)


class FoData(rr.Data):
    def __init__(self, bars: dict, fo: dict, files: list, development: set[str], holdout_from: str) -> None:
        super().__init__(None, {"development": development, "holdout_from": holdout_from}, SCHEDULE, Path("."))
        self.bars, self.fo, self.files, self.asked = bars, fo, files, []

    def daily(self, symbol):
        return self.bars[symbol]

    def fo_eod(self, name, before):
        self.asked.append((name, before))
        return self.fo                                                  # ignores the cut: the reader's own check must catch a leak

    def fo_eod_files(self, before):
        return self.files


def _bar(d: date):
    return SimpleNamespace(session=d, open=100.0, high=101.0, low=99.0, close=100.0, volume=0.0)


def test_iv_pctl_fo_eod_reaches_a_row_only_on_development_sessions():
    ds = sessions(date(2019, 1, 1), date(2019, 6, 28))
    dev = {d.isoformat() for d in ds if d < date(2019, 5, 1)}
    bars = {"NIFTY 50": [_bar(d) for d in ds if d.isoformat() in dev]}
    fo = {d: chain(d, date(2019, 12, 26), 0.15) for d in ds}
    row = {"name": "T", "timeframe": "day", "params": {"fo_eod": True}}
    data = FoData(bars, fo, [], dev, "2019-06-01")
    got = rr.development_input(row, data, "NIFTY 50")
    assert set(got.fo_eod) == {d for d in ds if d.isoformat() in dev}
    assert data.asked == [("NIFTY", "2019-06-01")]                      # the store is asked only for rows before the holdout start
    assert rr.development_input({**row, "params": {}}, data, "NIFTY 50").fo_eod is None
    leak = FoData(bars, fo, [], dev | {"2019-06-03"}, "2019-06-01")
    with pytest.raises(rr.HoldoutReadError):
        rr.development_input(row, leak, "NIFTY 50")


def test_iv_pctl_bars_digest_follows_the_development_files_only():
    ds = sessions(date(2019, 1, 1), date(2019, 3, 29))
    dev = {d.isoformat() for d in ds[:40]}
    bars = {"NIFTY 50": [_bar(d) for d in ds], "NIFTY BANK": [_bar(d) for d in ds]}
    files = [(d.isoformat(), "a" * 64, "LEGACY") for d in ds]
    row = {"name": "T", "timeframe": "day", "universe": ["NIFTY"], "detector": "backtest.tools.economic_hypotheses:rule_iv_percentile",
           "params": {"fo_eod": True}}

    def digest(fs, params=row["params"]):
        return rr.bars_digest({**row, "params": params}, FoData(bars, {}, fs, dev, ds[45].isoformat()))

    base = digest(files)
    changed_dev = [(files[0][0], "b" * 64, "LEGACY")] + files[1:]
    changed_late = files[:-1] + [(files[-1][0], "b" * 64, "LEGACY")]   # not a development session
    assert digest(changed_dev) != base and digest(changed_late) == base
    assert digest(files, {}) != base                                   # a row that does not read the store has no store part


def test_iv_pctl_store_chain_cuts_by_date_band_and_futures_listed_expiries(tmp_path):
    store = Store(tmp_path / "fo_eod.sqlite3")
    rows = []
    for day in ("2019-01-02", "2019-01-03"):
        rows.append((day, "NIFTY", "FUTIDX", "2019-01-31", 0.0, "XX", 10000.0, 100))
        rows.append((day, "NIFTY", "OPTIDX", "2019-01-31", 10500.0, "CE", 20.0, 50))       # 5 % away: kept
        rows.append((day, "NIFTY", "OPTIDX", "2019-01-31", 12000.0, "CE", 1.0, 50))        # 20 % away: outside the band
        rows.append((day, "NIFTY", "OPTIDX", "2019-01-10", 10000.0, "PE", 60.0, 50))       # weekly: no same-expiry future
        rows.append((day, "BANKNIFTY", "FUTIDX", "2019-01-31", 0.0, "XX", 27000.0, 100))
    with store.connect() as conn:
        conn.executemany("INSERT INTO fo_eod (trade_date, symbol, instrument, expiry, strike, option_type, close, contracts, source_format) "
                         "VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'LEGACY')", rows)
        conn.execute("INSERT INTO fo_files VALUES ('2019-01-02', 'f', 'abc', 'LEGACY', 5, 0, 0, 'x')")
        conn.execute("INSERT INTO fo_files VALUES ('2019-01-03', 'g', 'def', 'LEGACY', 5, 0, 0, 'x')")
    got = store.chain("NIFTY", "2019-01-03", rr.FO_EOD_BAND)
    assert list(got) == [date(2019, 1, 2)]                              # the 3 Jan row is never read
    assert [(r.expiry, r.strike, r.option_type, r.future) for r in got[date(2019, 1, 2)]] == \
        [("2019-01-31", 10500.0, "CE", 10000.0), ("2019-01-31", 0.0, "XX", 10000.0)]
    assert store.files("2019-01-03") == [("2019-01-02", "abc", "LEGACY")]


def test_iv_pctl_row_is_runnable_and_reads_the_store():
    row = next(r for r in rr.load_registry()["rules"] if r["name"] == "ECON_IV_PCTL_OPTION_BUY")
    assert not row.get("unavailable") and row["params"] == {"fo_eod": True} and row["universe"] == ["NIFTY", "BANKNIFTY"]
    assert row["detector"] == "backtest.tools.economic_hypotheses:rule_iv_percentile" and str(row["registered"]) == "2026-11-14"
    spec = eh._prereg()["hypotheses"]["H5_iv_percentile"]
    assert spec["primary"]["pctl"] == 30 and spec["primary"]["lookback_days"] == 365                # the 14 Nov values, unchanged
    assert {k: v["pctl"] for k, v in spec["neighbours"].items()} == {"20th": 20, "40th": 40}
    assert "ECON_IV_PCTL_OPTION_BUY" not in eh._prereg()["unavailable"]


def test_iv_pctl_missing_store_fails_the_row(tmp_path):
    data = rr.Data(None, {"development": set(), "holdout_from": "2024-04-30"}, SCHEDULE, tmp_path)
    with pytest.raises(FileNotFoundError):
        data.fo_eod("NIFTY", "2024-04-30")
    assert not (tmp_path / rr.FO_EOD_STORE).exists()                     # never creates an empty store in its place

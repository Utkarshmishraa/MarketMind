"""T-3450 economic hypotheses (backtest/tools/economic_hypotheses.py) on synthetic bars and the real session calendar: the overnight /
intraday decomposition by close location, VIX and gap; the first minutes held to the close; gap fade by size and liquidity bucket; the
expiry-day fade by expiry day and era; the registry rows against their pre-registration; India VIX reaching a row only on its own
development sessions. Fails on the old code: neither the module, the rows nor RuleInput.vix existed.
"""
from __future__ import annotations

import json
from datetime import date, datetime, time, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

import shared.session
from backtest import research_rules as rr
from backtest.tools import economic_hypotheses as eh
from shared.session import IST
from shared.contracts.bar import Bar

SCHEDULE = shared.session.load()


def day(d: date, o, h, low, c, v=0.0):
    return SimpleNamespace(session=d, open=float(o), high=float(h), low=float(low), close=float(c), volume=float(v))


def sessions(first: date, last: date) -> list[date]:
    out, d = [], first
    while d <= last:
        if SCHEDULE.is_trading_day(d):
            out.append(d)
        d += timedelta(days=1)
    return out


def inp(symbol, bars, **kw):
    return rr.RuleInput(symbol, bars, schedule=SCHEDULE, **kw)


def session_bars(d: date, path: list[float]) -> list:
    """A full 75-candle 5-minute session: candle i closes at path[i] (the rest flat at the last value)."""
    closes = path + [path[-1]] * (75 - len(path))
    at, out, prev = datetime.combine(d, time(9, 15), IST), [], closes[0]
    for c in closes:
        out.append(Bar(at, prev, max(prev, c), min(prev, c), c, 1.0))
        prev, at = c, at + timedelta(minutes=5)
    return out


P = {name: rule.primary for name, rule in eh.RULES.items()}


def test_decomposition_keeps_each_leg_under_its_condition():
    ds = sessions(date(2019, 2, 4), date(2019, 2, 6))
    bars = [day(ds[0], 100, 101, 99, 100.9), day(ds[1], 101.6, 102, 99, 99.2), day(ds[2], 99, 100, 98, 99.5)]
    vix = {ds[0]: 21.0, ds[1]: 12.0}
    got = {(e["line"], e["signal_day"]): (e["entry_price"], e["exit_price"]) for e in
           eh.decomposition(inp("NIFTY 50", bars, vix=vix), P["decomposition"], rr.PRIMARY)}
    d0, d1, d2 = (d.isoformat() for d in ds)   # an intraday leg's signal day is its own session
    # day 0 closes in its top quarter with VIX 21 (high): overnight 100.9 -> 101.6; the next day opens +0.69 % (gap up)
    assert got[("overnight|close_top", d0)] == (100.9, 101.6) and got[("overnight|vix_high", d0)] == (100.9, 101.6)
    assert got[("intraday|close_top", d1)] == (101.6, 99.2) and got[("intraday|gap_up", d1)] == (101.6, 99.2)
    # day 1 closes in its bottom quarter with VIX 12 (low); the next open is -0.2 %: no gap line
    assert got[("overnight|close_bottom", d1)] == (99.2, 99.0) and got[("intraday|vix_low", d2)] == (99.0, 99.5)
    assert not any(line.startswith("intraday|gap") and sd == d2 for line, sd in got)
    assert all(line in {x for x, _ in eh.DETECTORS["rule_decomposition"].tries} for line, _ in got)


def test_decomposition_needs_consecutive_known_sessions():
    bars = [day(date(2019, 2, 1), 100, 101, 99, 100.9), day(date(2019, 2, 5), 101, 102, 100, 101)]   # Mon 4 Feb skipped
    assert eh.decomposition(inp("NIFTY 50", bars), P["decomposition"], rr.PRIMARY) == []


def test_gap_fade_buckets_by_gap_size_and_liquidity():
    ds = sessions(date(2019, 1, 1), date(2019, 2, 28))[:22]
    # 20 sessions of Rs 250 crore traded value (close 100 x 2.5 crore shares), then a 1.5 % gap up that comes back to the close
    bars = [day(d, 100, 101, 99, 100, 2.5e7) for d in ds[:21]] + [day(ds[21], 101.5, 102, 99.8, 100.2, 2.5e7)]
    got = eh.gap_fade(inp("AAA", bars), P["gap_fade"], rr.PRIMARY)
    assert [(e["line"], e["side"], e["entry_price"], e["exit_price"], e["outcome"]) for e in got] == \
        [("gap_mid|liq_mid", -1, 101.5, 100.0, "TARGET")]
    wide = eh.gap_fade(inp("AAA", bars), {**P["gap_fade"], "edges": [0.75, 1.5, 3.0]}, rr.PRIMARY)
    assert [e["line"] for e in wide] == ["gap_mid|liq_mid"]          # 1.5 % is the bottom of the wider mid bucket
    small = [day(d, 100, 101, 99, 100, 1e5) for d in ds[:21]] + [day(ds[21], 97.5, 98, 97, 97.2, 1e5)]
    assert [(e["line"], e["side"], e["outcome"]) for e in eh.gap_fade(inp("AAA", small), P["gap_fade"], rr.PRIMARY)] == \
        [("gap_large|liq_low", 1, "CLOSE")]
    index = [day(d, 100, 101, 99, 100) for d in ds[:2]] + [day(ds[2], 100.6, 100.8, 100.1, 100.3)]
    assert [e["line"] for e in eh.gap_fade(inp("NIFTY 50", index), P["gap_fade"], rr.PRIMARY)] == ["gap_small|index"]
    assert eh.gap_fade(inp("AAA", index), P["gap_fade"], rr.PRIMARY) == []   # a stock needs liq_days sessions before the day


def test_first_minutes_holds_the_opening_direction_to_the_close():
    d = sessions(date(2019, 2, 4), date(2019, 2, 4))[0]
    path = [100, 100.2, 100.4, 100.5, 100.6, 100.8, 101, 101.5, 101.2]
    got = eh.first_minutes(inp("NIFTY 50", [], intraday={d: session_bars(d, path)}, bar_minutes=5), P["first_minutes"], rr.PRIMARY)
    assert [(e["line"], e["side"], e["entry_price"], e["exit_price"]) for e in got] == [("rest|long", 1, 100.8, 101.2)]
    short = eh.first_minutes(inp("NIFTY 50", [], intraday={d: session_bars(d, path)[:60]}, bar_minutes=5), P["first_minutes"], rr.PRIMARY)
    assert short == []                                                  # not a full session


def test_expiry_days_come_from_the_modelled_calendar():
    model = eh._model()
    assert eh.is_expiry_day("NIFTY", date(2019, 2, 28), model)         # last Thursday of February 2019 (monthly)
    assert eh.is_expiry_day("NIFTY", date(2019, 2, 14), model)         # a weekly Thursday
    assert not eh.is_expiry_day("NIFTY", date(2019, 2, 27), model)
    assert eh.is_expiry_day("NIFTY", date(2025, 9, 30), model)         # Tuesday expiries from 1 Sep 2025 (NSE/FAOP/68747)
    assert not eh.is_expiry_day("NIFTY", date(2025, 9, 25), model)


def test_expiry_fade_lines_by_expiry_day_and_era():
    days = [date(2019, 2, 27), date(2019, 2, 28), date(2025, 9, 30)]
    up = [100, 100.3, 100.5, 100.7, 100.9, 101, 100.8, 100.4]
    x = inp("NIFTY 50", [], intraday={d: session_bars(d, up) for d in days}, bar_minutes=5)
    got = {e["signal_day"]: (e["line"], e["side"], e["entry_price"], e["exit_price"]) for e in eh.expiry_fade(x, P["expiry_fade"], rr.PRIMARY)}
    assert got == {"2019-02-27": ("other|pre2025", -1, 101.0, 100.4), "2019-02-28": ("expiry|pre2025", -1, 101.0, 100.4),
                   "2025-09-30": ("expiry|post2025", -1, 101.0, 100.4)}
    assert eh.expiry_fade(inp("AAA", [], intraday=x.intraday, bar_minutes=5), P["expiry_fade"], rr.PRIMARY) == []   # indices only


def test_the_registry_rows_are_the_pre_registration():
    body = json.loads(eh.PREREG.read_text(encoding="utf-8"))
    rows = {r["name"]: r for r in rr.load_registry()["rules"] if r["ticket"] == "T-3450"}
    assert set(rows) == {"ECON_DECOMP_INDEX", "ECON_DECOMP_STOCKS", "ECON_FIRST_MINUTES_INDEX", "ECON_GAP_FADE_INDEX", "ECON_GAP_FADE_STOCKS",
                         "ECON_EXPIRY_FADE_INDEX", "ECON_IV_PCTL_OPTION_BUY", *body["unavailable"]}
    for name, row in rows.items():
        rr.check_row(row)
        assert row["status"] == "NOT CERTIFIED" and row["preregistration"] == eh.PREREG.name and str(row["registered"]) == "2026-11-14"
        tries = rr.declared_tries(row)
        assert any(r == rr.PRIMARY for _, r in tries) and len(rr.rule_version(row)) == 12
        if name in body["unavailable"]:
            assert row["unavailable"] and row["universe"] == []
        else:
            assert len({r for _, r in tries}) == 3                      # one primary, two neighbours
    for key, spec in body["hypotheses"].items():
        rule = next(r for r in eh.RULES.values() if key.endswith(r.name))
        assert rule.primary == spec["primary"] and rule.neighbours == spec["neighbours"] and list(rule.lines) == spec["lines"]
    assert all(s["url"].startswith("https://") and s["retrieved"] for s in body["sources"] + body["market_rules"]["split_citations"])


class VixData(rr.Data):
    def __init__(self, bars: dict, development: set[str], holdout_from: str) -> None:
        super().__init__(None, {"development": development, "holdout_from": holdout_from}, SCHEDULE, Path("."))
        self.bars = bars

    def daily(self, symbol):
        return self.bars[symbol]


def test_vix_reaches_a_row_only_on_its_development_sessions():
    ds = sessions(date(2019, 1, 1), date(2019, 6, 28))
    bars = {"NIFTY 50": [day(d, 100, 101, 99, 100) for d in ds if d < date(2019, 5, 1)], rr.VIX_SYMBOL: [day(d, 15, 16, 14, 15) for d in ds]}
    dev = {d.isoformat() for d in ds if d < date(2019, 5, 1)}
    row = {"name": "T", "timeframe": "day", "params": {"vix_bars": True}}
    got = rr.development_input(row, VixData(bars, dev, "2019-06-01"), "NIFTY 50")
    assert set(got.vix) == {d for d in ds if d.isoformat() in dev}
    assert rr.development_input({**row, "params": {}}, VixData(bars, dev, "2019-06-01"), "NIFTY 50").vix is None
    leak = dev | {"2019-06-03"}                                   # only the VIX series has a bar that day
    with pytest.raises(rr.HoldoutReadError):
        rr.development_input(row, VixData(bars, leak, "2019-06-01"), "NIFTY 50")

"""T-3249: oscillators and crossovers in the research rule library, per timeframe and market type (shared.contracts.indicators,
backtest/tools/oscillator_rules.py, the research_rules.yaml rows, backtest/research_rules.py market_type / market_cells).

Fixed fixtures and a fixed session, no data root. Fails on the old code: there was no Stochastic, CCI or Williams %R, no oscillator detector,
no market-type label on a research signal and no market_cells in the library's output.
"""
from __future__ import annotations

import json
import sys
import types
from datetime import date, datetime, time, timedelta
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from backtest import research_rules as rr
from backtest.tools import oscillator_rules as orl
from shared.session import IST
from shared.contracts.bar import Bar
from shared.contracts import indicators as ind

# ------------------------------------------------------------------------------------------------- indicator values, worked by hand

HIGHS = [10.0, 12.0, 11.0, 13.0, 14.0]
LOWS = [8.0, 9.0, 7.0, 10.0, 11.0]
CLOSES = [9.0, 11.0, 10.0, 12.0, 13.0]


def test_williams_r_against_hand_worked_values():
    got = ind.williams_r(HIGHS, LOWS, CLOSES, 3)
    assert got[:2] == [None, None]
    assert got[2] == pytest.approx(-40.0)            # HH 12, LL 7, close 10: -100 x (12 - 10) / 5
    assert got[3] == pytest.approx(-100 * (13 - 12) / 6)
    assert got[4] == pytest.approx(-100 * (14 - 13) / 7)
    assert ind.williams_r([5.0] * 4, [5.0] * 4, [5.0] * 4, 3) == [None] * 4   # a flat window has no %R, never a filler


def test_slow_stochastic_against_hand_worked_values():
    k, d = ind.stochastic(HIGHS, LOWS, CLOSES, 3, 2, 2)
    # raw %K: i2 100 x (10 - 7) / 5 = 60; i3 100 x 5 / 6 = 83.33; i4 100 x 6 / 7 = 85.71; slow %K = SMA 2 of raw; %D = SMA 2 of slow %K
    assert k[:3] == [None] * 3 and d[:4] == [None] * 4
    assert k[3] == pytest.approx((60 + 500 / 6) / 2)
    assert k[4] == pytest.approx((500 / 6 + 600 / 7) / 2)
    assert d[4] == pytest.approx(((60 + 500 / 6) / 2 + (500 / 6 + 600 / 7) / 2) / 2)


def test_cci_against_hand_worked_values():
    got = ind.cci(HIGHS, LOWS, CLOSES, 3)
    # TP = 27/3, 32/3, 28/3, 35/3, 38/3. i2: mean 29/3, mean deviation 2/3 -> (-1/3) / 0.01 = -33.33
    # i3: mean 95/9, mean deviation 22/27 -> (10/9) / (0.015 x 22/27) = 90.909
    assert got[:2] == [None, None]
    assert got[2] == pytest.approx(-100 / 3)
    assert got[3] == pytest.approx(1000 / 11)


def test_the_window_mean_is_the_one_sma_on_defined_values():
    rng = np.random.default_rng(3)
    values = list(rng.normal(100, 5, 60))
    assert ind._window_mean(values, 7) == ind.sma(values, 7)                      # bit for bit
    assert ind._window_mean([1.0, None, 3.0, 5.0], 2) == [None, None, None, 4.0]  # an undefined value spoils its windows


def test_rsi_macd_ema_sma_dema_come_from_the_one_implementations():
    bars = _day_bars([100 + 3 * np.sin(i / 5) + i * 0.05 for i in range(120)])
    closes = [b.close for b in bars]
    assert orl.series("rsi:14", bars) == ind.rsi(closes, 14)
    assert orl.series("macd_signal:12,26,9", bars) == ind.macd(closes, 12, 26, 9)[1]
    assert orl.series("ema:9", bars) == ind.ema(closes, 9) and orl.series("sma:50", bars) == ind.sma(closes, 50)
    assert orl.series("dema:10", bars) == ind.dema(closes, 10)


# ------------------------------------------------------------------------------------------------- fixtures

def _day_bars(closes, start=date(2020, 1, 1), spread=0.5):
    out, d = [], start
    prev = closes[0]
    for c in closes:
        while d.weekday() >= 5:
            d += timedelta(days=1)
        o = prev
        out.append(SimpleNamespace(session=d, open=o, high=max(o, c) + spread, low=min(o, c) - spread, close=c, volume=1000.0))
        prev, d = c, d + timedelta(days=1)
    return out


def _wavy(n=400, seed=11):
    rng = np.random.default_rng(seed)
    return [100 * float(np.exp(x)) for x in np.cumsum(rng.normal(0, 0.012, n))]


FAMILIES = {r["name"]: r for r in rr.load_registry()["rules"] if r["ticket"] == "T-3249" and not r.get("baseline")}
FAST = {r["name"]: r for r in rr.load_registry()["rules"] if r["ticket"] == "T-3249" and r.get("baseline")}


def _expected(params, bars):
    """The signals by plain comparisons (not the detector's code path): the bar a series crosses, and its side."""
    out = []
    if params["signal"] == "level":
        v = orl.series(params["series"], bars)
        up, down = params["long_up"], params["short_down"]
        for i in range(1, len(v)):
            if v[i - 1] is None or v[i] is None:
                continue
            if v[i - 1] <= up < v[i]:
                out.append((i, 1))
            if v[i - 1] >= down > v[i]:
                out.append((i, -1))
        return out
    f, s = orl.series(params["fast"], bars), orl.series(params["slow"], bars)
    for i in range(1, len(f)):
        if None in (f[i - 1], s[i - 1], f[i], s[i]):
            continue
        if f[i - 1] <= s[i - 1] and f[i] > s[i] and ("long_below" not in params or s[i] < params["long_below"]):
            out.append((i, 1))
        if f[i - 1] >= s[i - 1] and f[i] < s[i] and ("short_above" not in params or s[i] > params["short_above"]):
            out.append((i, -1))
    return out


# ------------------------------------------------------------------------------------------------- the detector

@pytest.mark.parametrize("name", sorted(n for n in FAMILIES if n.endswith("_INDEX")))
def test_every_family_fires_at_the_crossing_bar_on_its_side(name):
    params = FAMILIES[name]["params"]
    bars = _day_bars(_wavy(1500))
    got = orl.signals(params, bars)
    assert got == _expected(params, bars)
    assert {side for _, side in got} == {1, -1}, "the fixture walks up and down: both sides fire"


def test_rsi_re_cross_of_30_fires_on_the_rebound_bar_long_and_the_50_cross_does_not():
    closes = [200.0 - i for i in range(40)] + [170.0]          # 40 falling bars, then one +10 bar: RSI from 0 to ~43
    bars = _day_bars(closes)
    rsi = ind.rsi([b.close for b in bars], 14)
    assert rsi[-2] < 30 <= rsi[-1] < 50
    assert orl.signals(FAMILIES["OSC_RSI_30_70_INDEX"]["params"], bars)[-1] == (len(bars) - 1, 1)
    assert all(i != len(bars) - 1 for i, _ in orl.signals(FAMILIES["OSC_RSI_50_INDEX"]["params"], bars))
    mirror = _day_bars([100.0 + i for i in range(40)] + [129.0])   # the mirror: a -10 bar after 40 rising ones crosses 70 down: short
    assert orl.signals(FAMILIES["OSC_RSI_30_70_INDEX"]["params"], mirror)[-1] == (len(mirror) - 1, -1)


def test_ema_cross_fires_on_the_jump_bar():
    closes = [1000.0 - 0.5 * i for i in range(80)] + [1100.0] * 5   # a steady fall (EMA 9 under EMA 21), then a jump: the cross is that bar
    bars = _day_bars(closes)
    assert orl.signals(FAMILIES["XO_EMA_9_21_INDEX"]["params"], bars) == [(80, 1)]


def test_the_stochastic_counts_only_inside_its_zone():
    params = FAMILIES["OSC_STOCH_20_80_INDEX"]["params"]
    bars = _day_bars(_wavy(600, seed=5))
    k, d = orl.series(params["fast"], bars), orl.series(params["slow"], bars)
    got = orl.signals(params, bars)
    assert got and all((d[i] < 20) if side > 0 else (d[i] > 80) for i, side in got)
    anywhere = orl.signals({**params, "long_below": None, "short_above": None}, bars)
    assert len(anywhere) > len(got)


def _five_minute_sessions(days: list[date], seed=2) -> dict:
    rng = np.random.default_rng(seed)
    price, out = 1000.0, {}
    for day in days:
        rows, at = [], datetime.combine(day, time(9, 15), IST)
        for _ in range(75):
            o = price
            c = o * (1 + rng.normal(0, 0.002))
            rows.append(Bar(at, o, max(o, c) * 1.0005, min(o, c) * 0.9995, c, 100.0))
            price, at = c, at + timedelta(minutes=5)
        out[day] = rows
    return out


def _weekdays(first: date, n: int) -> list[date]:
    out, d = [], first
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d += timedelta(days=1)
    return out


KINDS = {0: "TREND_UP", 1: "RANGE", 2: "TREND_DOWN"}


def _kind(day: date) -> str | None:
    return None if day.day == 1 else KINDS[day.toordinal() % 3]


def test_the_index_detector_reads_every_timeframe_and_labels_each_signal_with_its_market_type():
    days = _weekdays(date(2021, 2, 1), 30)
    intraday = _five_minute_sessions(days)
    daily = [SimpleNamespace(session=d, open=r[0].open, high=max(b.high for b in r), low=min(b.low for b in r), close=r[-1].close, volume=1.0)
             for d, r in intraday.items()]
    params = FAMILIES["OSC_RSI_50_INDEX"]["params"]
    inp = rr.RuleInput("NIFTY 50", daily, intraday, 5, None, "all", params, None, None, _kind)
    events = orl.research_rule(inp)
    lines = {e["line"] for e in events}
    assert {line.split("|")[0] for line in lines} >= {"5m", "15m", "30m", "45m", "60m"}
    assert lines <= {line for line, _ in orl.research_rule.tries}
    for e in events:
        tf, side, kind = e["line"].split("|")
        signal_day = date.fromisoformat(e["signal_day"])
        assert kind == _kind(signal_day) and side == ("long" if e["side"] > 0 else "short")
        assert e["reading"] in orl.HOLDS
    # the trade: in at the next candle's open, out at the close of the hold-th candle (15 minutes, the shared resampler's candles)
    from backtest.core.data import resample
    base = [b for d in days for b in intraday[d]]
    fifteen = resample(base, 15)
    sig = orl.signals(params, fifteen)
    i, side = next((i, s) for i, s in sig if _kind(fifteen[i].session) and i + 10 < len(fifteen))
    e = next(x for x in events if x["line"].startswith("15m|") and x["reading"] == rr.PRIMARY and x["signal_day"] == fifteen[i].session.isoformat()
             and x["level"] == round(fifteen[i].close, 4))
    assert e["entry_price"] == round(fifteen[i + 1].open, 4) and e["exit_price"] == round(fifteen[i + 10].close, 4)
    assert e["gross_pct"] == pytest.approx(side * (fifteen[i + 10].close / fifteen[i + 1].open - 1) * 100)
    assert any(x["outcome"] == "OPEN" and x["gross_pct"] is None for x in events)    # a signal near the end has no outcome yet
    assert not any(_kind(date.fromisoformat(x["signal_day"])) is None for x in events)   # no label: not scored


def test_the_stock_rows_read_day_candles_only():
    row = FAMILIES["OSC_RSI_50_STOCKS"]
    assert row["timeframe"] == "day" and row["universe"] == ["FNO_STOCKS"]
    assert {line.split("|")[0] for line, _ in rr.declared_tries(row)} == {"day"}
    bars = _day_bars(_wavy())
    events = orl.research_rule_day(rr.RuleInput("AAA", bars, None, None, None, "all", row["params"], None, None, lambda d: "RANGE"))
    assert events and {e["line"].split("|")[0] for e in events} == {"day"}


def test_a_forward_input_scores_no_signal_before_its_first_session():
    bars = _day_bars(_wavy())
    first = bars[300].session
    events = orl.research_rule_day(rr.RuleInput("AAA", bars, None, None, first, rr.PRIMARY, FAMILIES["XO_EMA_9_21_STOCKS"]["params"], None, None,
                                                lambda d: "TREND_UP"))
    assert events and all(e["signal_day"] >= first.isoformat() and e["reading"] == rr.PRIMARY for e in events)


# ------------------------------------------------------------------------------------------------- the registry

def test_every_registry_row_loads_and_checks():
    reg = rr.load_registry()
    for row in reg["rules"]:
        rr.check_row(row)
        assert rr.declared_tries(row) and len(rr.rule_version(row)) == 12
    assert rr.main(["check"]) == 0
    assert len(FAMILIES) == 22
    families = {n.rsplit("_", 1)[0] for n in FAMILIES}
    assert families == {"OSC_RSI_30_70", "OSC_RSI_50", "OSC_STOCH_20_80", "OSC_MACD_SIGNAL", "OSC_MACD_ZERO", "OSC_CCI_100", "OSC_WILLR_80_20",
                        "XO_EMA_9_21", "XO_EMA_20_50", "XO_SMA_50_200", "XO_DEMA_10_20"}
    for name, row in FAMILIES.items():
        assert row["status"] == "NOT CERTIFIED" and row["sides"] == "both" and row["costs"] == "futures"
        assert row["universe"] == (["NIFTY", "BANKNIFTY"] if name.endswith("_INDEX") else ["FNO_STOCKS"])
    index = FAMILIES["OSC_MACD_SIGNAL_INDEX"]
    assert len(rr.declared_tries(index)) == 6 * 2 * 3 * 3        # timeframes x sides x market types x readings


def test_a_row_with_an_unknown_series_is_refused_by_name():
    row = {**FAMILIES["OSC_RSI_50_INDEX"], "params": {"signal": "level", "series": "rsx:14", "long_up": 50, "short_down": 50}}
    with pytest.raises(rr.RegistryError, match="OSC_RSI_50_INDEX"):
        rr.check_row(row)


# ------------------------------------------------------------------------------------------------- the library: market type and cells

SESSION = date(2022, 3, 1)
HOLDOUT_FROM = "2021-09-01"


class CellData(rr.Data):
    """Day bars only, NIFTY's regime through the real ``Data.market_type`` (backtest.core.engine.regime_labeller) on a fake cache."""

    def __init__(self, bars, development):
        cache = SimpleNamespace(daily=lambda symbol: bars[symbol])
        super().__init__(cache, {"development": development, "holdout_from": HOLDOUT_FROM}, None, Path("."),
                         {"stats": {"regime_benchmark": "NIFTY 50"}})
        self.bars = bars

    def symbols(self, universe):
        return {"FNO_STOCKS": ["AAA", "BBB"], "NIFTY": ["NIFTY 50"], "BANKNIFTY": ["NIFTY BANK"]}[universe]

    def daily(self, symbol):
        return self.bars[symbol]


def _cell_data():
    bars = {}
    for seed, s in enumerate(["AAA", "BBB", "NIFTY 50", "NIFTY BANK"]):
        bars[s] = [b for b in _day_bars(_wavy(900, seed=seed + 20), start=date(2019, 1, 1)) if b.session <= SESSION]
    dev = {b.session.isoformat() for b in bars["NIFTY 50"] if b.session.isoformat() < "2021-06-01"}
    return CellData(bars, dev)


def test_the_market_type_is_the_backtests_regime_label_and_reads_no_later_bar():
    from backtest.selection import load_config
    from shared.contracts.daily_trend import before, trend
    data = _cell_data()
    nifty = data.bars["NIFTY 50"]
    seen = set()
    for b in nifty[100:400:7]:
        want = trend(before(nifty, b.session), load_config())["trend"]
        assert data.market_type(b.session) == (None if want == "UNAVAILABLE" else want)
        seen.add(data.market_type(b.session))
    assert seen <= {"TREND_UP", "RANGE", "TREND_DOWN"} and len(seen) >= 2
    day = nifty[300].session
    spoiled = _cell_data()
    for b in spoiled.bars["NIFTY 50"]:
        if b.session >= day:
            b.close *= 3                                            # a later bar changed: the day's label does not move
    assert spoiled.market_type(day) == data.market_type(day)


def test_the_night_reports_every_market_type_cell_with_its_tier(tmp_path):
    from option_charges import load_costs
    data = _cell_data()
    path = tmp_path / "research_rules.yaml"
    rows = [{**FAMILIES["XO_EMA_9_21_STOCKS"], "registered": "2022-01-03", "universe": ["FNO_STOCKS", "NIFTY"]}]
    path.write_text(json.dumps({"schema": rr.SCHEMA, "night": {"max_minutes": 45}, "rules": rows}, default=str), encoding="utf-8")
    registry = rr.load_registry(path)
    out = tmp_path / "root" / rr.OUT
    body = rr.night(SESSION, data, registry=registry, costs=load_costs(), out=out, ledger=tmp_path / "trials.jsonl",
                    now=lambda: datetime(2022, 3, 1, 12, 0))
    rule = body["rules"][0]
    assert rule["state"] == "OK" and rule["cell_fields"] == ["timeframe", "side", "market_type"]
    cells = body["market_cells"]
    assert {(c["side"], c["market_type"]) for c in cells} == {(s, k) for s in ("long", "short") for k in ("TREND_UP", "RANGE", "TREND_DOWN")}
    assert all(c["timeframe"] == "day" and c["rule"] == "XO_EMA_9_21_STOCKS" and c["tier"] in rr.TIERS for c in cells)
    assert sum(c["n"] or 0 for c in cells) > 0 and all("win_pct" in c and "mean_net_pct" in c and "t" in c for c in cells if c["n"])
    from backtest import trial_ledger
    studies = trial_ledger.one_try_count(runtime=None)["parts"]["studies"]   # T-3363: every recorded search counts too
    assert body["tries_counted"] == studies + 6 * 3 + 6            # every cell x reading on development, every cell's primary forward
    assert "Holm" in body["market_cells_basis"] and str(body["tries_counted"]) in body["market_cells_basis"]
    assert "NOT CERTIFIED" in body["market_cells_basis"]
    view = rr.view(tmp_path / "root")
    assert view["market_cells"] == json.loads(json.dumps(cells)) and view["market_cells_basis"] == body["market_cells_basis"]


# ------------------------------------------------------------------------------------------------- the FAST variants (T-3249 follow-up)

FAST_SETTINGS = {"OSC_RSI7_30_70": "OSC_RSI_30_70", "OSC_RSI9_30_70": "OSC_RSI_30_70", "OSC_RSI7_50": "OSC_RSI_50", "OSC_RSI9_50": "OSC_RSI_50",
                 "OSC_STOCH5_20_80": "OSC_STOCH_20_80", "OSC_MACD5_SIGNAL": "OSC_MACD_SIGNAL", "OSC_MACD8_SIGNAL": "OSC_MACD_SIGNAL",
                 "OSC_MACD5_ZERO": "OSC_MACD_ZERO", "OSC_MACD8_ZERO": "OSC_MACD_ZERO", "OSC_CCI10_100": "OSC_CCI_100",
                 "OSC_WILLR7_80_20": "OSC_WILLR_80_20", "XO_EMA_5_13": "XO_EMA_9_21", "XO_EMA_8_21": "XO_EMA_20_50", "XO_SMA_20_50": "XO_SMA_50_200",
                 "XO_DEMA_5_13": "XO_DEMA_10_20"}


def test_every_fast_variant_row_loads_checks_and_names_its_textbook_baseline():
    assert len(FAST) == 2 * len(FAST_SETTINGS) == 30
    assert {n.rsplit("_FAST_", 1)[0] for n in FAST} == set(FAST_SETTINGS)
    for name, row in FAST.items():
        setting, kind = name.rsplit("_FAST_", 1)
        rr.check_row(row)
        assert row["baseline"] == f"{FAST_SETTINGS[setting]}_{kind}" and row["baseline"] in FAMILIES
        assert row["status"] == "NOT CERTIFIED" and "TUNED VARIANT" in row["title"] and "selection bias" in row["title"]
        assert row["params"]["signal"] == FAMILIES[row["baseline"]]["params"]["signal"]
        assert row["params"] != FAMILIES[row["baseline"]]["params"]
        assert row["universe"] == FAMILIES[row["baseline"]]["universe"] and row["timeframe"] == FAMILIES[row["baseline"]]["timeframe"]
        lines = {line for line, _ in rr.declared_tries(row)}
        assert lines == {line for line, _ in rr.declared_tries(FAMILIES[row["baseline"]])}       # the same timeframe x side x market type cells
        assert {reading for _, reading in rr.declared_tries(row)} == {rr.PRIMARY, "hold 3", "hold 10"}
    assert orl.HOLDS_FAST == {rr.PRIMARY: 5, "hold 3": 3, "hold 10": 10}


def test_a_fast_detector_without_a_baseline_and_a_baseline_on_a_textbook_detector_are_refused():
    row = dict(FAST["XO_EMA_5_13_FAST_INDEX"])
    with pytest.raises(rr.RegistryError, match="baseline"):
        rr.check_row({k: v for k, v in row.items() if k != "baseline"})
    with pytest.raises(rr.RegistryError, match="baseline"):
        rr.check_row({**FAMILIES["XO_EMA_9_21_INDEX"], "baseline": "XO_EMA_9_21_INDEX"})


def test_every_fast_variant_counts_its_tries_in_the_library():
    reg = rr.load_registry()["rules"]
    total = sum(len(rr.declared_tries(r)) for r in reg)
    fast = sum(len(rr.declared_tries(r)) for r in reg if r.get("baseline"))
    assert fast == len(FAST_SETTINGS) * (6 * 2 * 3 * 3 + 1 * 2 * 3 * 3)       # INDEX: 6 timeframes; STOCKS: day; x sides x types x readings
    assert total - fast == sum(len(rr.declared_tries(r)) for r in reg if not r.get("baseline"))
    row = FAST["OSC_RSI7_30_70_FAST_INDEX"]
    rows = rr.trial_rows(row, "v1", "2026-11-08T20:00:00")                            # what the night registers for the row
    assert len(rows) == 6 * 2 * 3 * 3 + 6 * 2 * 3                                     # every cell x reading on development, every primary forward
    assert {r["family"] for r in rows} == {row["name"]} and {r["source"] for r in rows} == {"RESEARCH_RULE"}
    assert any("hold 3" in r["variant"] for r in rows) and any("hold 10" in r["variant"] for r in rows)


def test_the_fast_hold_exits_after_five_candles_with_three_and_ten_as_neighbours():
    closes = [1000.0 - 0.5 * i for i in range(80)] + [1100.0 + i for i in range(20)]
    bars = _day_bars(closes)
    inp = rr.RuleInput(symbol="NIFTY", daily=bars, params=FAST["XO_EMA_5_13_FAST_STOCKS"]["params"], market_type=lambda d: "RANGE")
    got = {e["reading"]: e for e in orl.research_rule_fast_day(inp)}
    assert set(got) == {rr.PRIMARY, "hold 3", "hold 10"}
    i = 80                                                                             # the jump bar is the cross; in at the next open
    for reading, hold in ((rr.PRIMARY, 5), ("hold 3", 3), ("hold 10", 10)):
        assert got[reading]["exit_price"] == pytest.approx(bars[i + hold].close)
        assert got[reading]["entry_price"] == pytest.approx(bars[i + 1].open)


@pytest.mark.parametrize("setting", sorted(FAST_SETTINGS))
def test_the_fast_variant_fires_no_later_than_its_baseline_on_the_same_series(setting):
    fast, base = FAST[f"{setting}_FAST_INDEX"]["params"], FAMILIES[f"{FAST_SETTINGS[setting]}_INDEX"]["params"]
    bars = _day_bars(_wavy(1500))
    assert orl.signals(fast, bars) == _expected(fast, bars)
    leads = orl.lead_bars(fast, base, bars)
    assert leads and all(0 <= x <= orl.LEAD_WINDOW for x in leads)
    assert orl.median_lead(fast, base, bars) >= 0


def test_on_a_turn_the_fast_ema_cross_fires_candles_before_the_textbook_one():
    closes = [1000.0 - 1.0 * i for i in range(80)] + [920.0 + 2.0 * i for i in range(40)]   # a steady fall, then a steady rise
    bars = _day_bars(closes)
    fast = orl.signals(FAST["XO_EMA_5_13_FAST_INDEX"]["params"], bars)
    base = orl.signals(FAMILIES["XO_EMA_9_21_INDEX"]["params"], bars)
    assert [s for _, s in fast] == [1] and [s for _, s in base] == [1]
    assert fast[0][0] < base[0][0]
    assert orl.lead_bars(FAST["XO_EMA_5_13_FAST_INDEX"]["params"], FAMILIES["XO_EMA_9_21_INDEX"]["params"], bars) == [base[0][0] - fast[0][0]]


def test_lead_bars_takes_the_latest_fast_signal_since_the_baselines_previous_one(monkeypatch):
    fake = {"fast": [(3, 1), (5, 1), (9, -1), (40, 1)], "base": [(8, 1), (12, -1), (14, 1), (70, 1)]}
    monkeypatch.setattr(orl, "signals", lambda params, bars: fake[params["k"]])
    # 8 long: latest fast long at or before 8 is 5 -> 3; 12 short: fast short 9 -> 3; 14 long: no fast long after 8 -> none;
    # 70 long: fast long 40 is more than LEAD_WINDOW back -> none
    assert orl.lead_bars({"k": "fast"}, {"k": "base"}, []) == [3, 3]
    assert orl.median_lead({"k": "fast"}, {"k": "base"}, []) == 3.0

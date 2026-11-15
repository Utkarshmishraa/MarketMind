"""T-2998: the premium model study in backtest.tools.iv_benchmark on fixed data, fixed clock.

Before T-2998 the benchmark could only measure the configured model: no candidate IV surface (skew in log-moneyness,
a days-to-expiry term), no fit on an early part scored on a later part, no per-trade gap per candidate and no decision
rule. Each test fails on that tool.
"""
import math
from datetime import date, datetime, time, timedelta

import pytest

from backtest.core import engine, load_config
from backtest.tools import iv_benchmark as ib
from shared.contracts.option_contract import Contract
from shared.session import IST
from shared.contracts.bar import Bar

DAY = date(2026, 10, 6)          # FIT part (fit_end = DAY)
NEXT = date(2026, 10, 7)         # SCORE part
EXPIRY = date(2026, 10, 27)
MODEL = {"realised_vol_lookback_sessions": 20, "realised_vol_multiplier": 1.0, "iv_floor": 0.1, "iv_cap": 1.2,
         "sessions_per_year": 252, "iv_model": {"kind": "REALISED_PROXY"}}
RATE = 0.065


def _daily(n=40):
    out, day = [], DAY - timedelta(days=n)
    for i in range(n):
        c = 1000 * (1.01 if i % 2 else 0.99)
        out.append(Bar(datetime.combine(day, time(9, 15), IST), c, c, c, c, 1))
        day += timedelta(days=1)
    return out


DAILY = _daily()
SIGMA = engine.realised_vol(DAILY, MODEL)
STRIKES = (960.0, 980.0, 1000.0, 1020.0, 1040.0)
CALLS = [Contract(f"XYZ26OCT{int(k)}CE", i, "XYZ", EXPIRY, k, "CE", 100) for i, k in enumerate(STRIKES)]


def _spot(day, n=360):
    start = datetime.combine(day, time(9, 15), IST)
    return [Bar(start + timedelta(minutes=i), 1000.0, 1000.0, 1000.0, 1000.0, 1000) for i in range(n)]


SPOT = _spot(DAY) + _spot(NEXT)


def market_iv(strike, a=0.05, c=3.0):
    x = math.log(strike / 1000.0)
    return SIGMA * math.exp(a + c * x * x)    # a smile: the market's IV rises away from the money


def _market(contract, scale=None):
    iv = market_iv(contract.strike) if scale is None else SIGMA * scale
    return engine.premium_bars(SPOT, contract, iv, RATE, 1)


class _Cache:
    def __init__(self, options):
        self.options = options   # {Contract: [Bar]}

    def captured_contracts(self):
        return {"XYZ": list(self.options)}

    def option_minutes(self, symbol):
        return next(v for c, v in self.options.items() if c.tradingsymbol == symbol)

    def bars(self, kind, name):
        return SPOT if name == "XYZ" else []

    def daily(self, name):
        return DAILY if name == "XYZ" else []


def _ctx(options):
    ctx = engine.Context(load_config(), _Cache(options))
    ctx.model, ctx.rate = MODEL, RATE
    return ctx


def test_the_fit_recovers_a_skew_and_a_term_per_days_to_expiry_bucket():
    xs = [i / 100 for i in range(-10, 11)]
    pts = [("STOCK", x, "14-29", 0.1 - 0.5 * x + 2 * x * x) for x in xs for _ in range(2)]
    pts += [("STOCK", x, "0", 0.4 - 0.5 * x + 2 * x * x) for x in xs for _ in range(2)]
    skew = ib.fit_surface(pts, "SKEW")["STOCK"]
    assert skew["b"] == pytest.approx(-0.5, abs=0.05) and skew["c"] == pytest.approx(2.0, abs=0.3)
    assert skew["a"] == pytest.approx(0.25, abs=0.02) and skew["d"] == {}   # one level for both buckets
    pts += [("STOCK", 0.0, "1-2", 0.9)] * 5                             # too few points: no term of its own
    both = ib.fit_surface(pts, "BOTH")["STOCK"]
    assert both["d"]["14-29"] == pytest.approx(0.1, abs=0.02) and both["d"]["0"] == pytest.approx(0.4, abs=0.02)
    assert both["b"] == pytest.approx(-0.5, abs=0.05) and both["c"] == pytest.approx(2.0, abs=0.3)
    assert "1-2" not in both["d"]
    dte = ib.fit_surface(pts, "SHORT_DATED")["STOCK"]
    assert dte["b"] == dte["c"] == 0.0 and dte["d"]["0"] > dte["d"]["14-29"]
    assert ib.fit_surface(pts[:10], "SKEW")["STOCK"]["a"] == 0.0     # a class below MIN_FIT_POINTS gets no term
    clipped = ib.fit_surface([("INDEX", 0.0, "0", 5.0)] * 40, "SHORT_DATED")["INDEX"]
    assert clipped["d"]["0"] == pytest.approx(ib.FIT_Y_CLIP)          # a solver outlier is clipped before the fit


def test_the_surface_multiplies_the_configured_iv_and_clips_x_and_the_multiplier():
    cell = {"a": 0.0, "b": 0.0, "c": 3.0, "d": {"0": 0.2}}
    vol = ib.SurfaceVol(0.2, 1100.0, cell, "14-29")
    assert vol(1000.0) == pytest.approx(0.2 * math.exp(3 * math.log(1.1) ** 2))
    assert ib.SurfaceVol(0.2, 1000.0, cell, "0")(1000.0) == pytest.approx(0.2 * math.exp(0.2))
    far = ib.SurfaceVol(0.2, 3000.0, {"a": 0.0, "b": 0.0, "c": 3.0}, "0")(1000.0)
    assert far == pytest.approx(0.2 * math.exp(3 * ib.X_CLIP ** 2))                 # x priced at the edge
    assert ib.SurfaceVol(0.2, 1000.0, {"a": 5.0}, "0")(1000.0) == pytest.approx(0.2 * ib.FACTOR_CLIP[1])
    path = engine.IvPath(0.3, 1000.0, 2.0, 0.1, 1.2)
    assert ib.SurfaceVol(path, 1000.0, {"a": 0.1}, "0")(1100.0) == pytest.approx(path(1100.0) * math.exp(0.1))


def test_a_skew_fitted_on_the_early_part_prices_the_held_out_smile():
    ctx = _ctx({c: _market(c) for c in CALLS})
    got = ib.study_snapshot(ctx, DAY)
    skew = got["surfaces"]["SKEW"]["STOCK"]
    assert skew["n"] == 35 and skew["c"] == pytest.approx(3.0, rel=0.1) and skew["a"] == pytest.approx(0.05, abs=0.01)
    lv = got["level_error"]
    base, cand = lv["SCORE|MODEL|STOCK"], lv["SCORE|SKEW|STOCK"]
    assert base["n"] == cand["n"] == 35                                  # NEXT's points are scored, not fitted
    assert base["median"] < -0.02 and cand["median_abs"] < 0.005 < base["median_abs"]
    assert lv["SCORE|SHORT_DATED|STOCK"]["median_abs"] < base["median_abs"]   # a level term helps, less than the smile
    assert got["iv_gap_vol_points"]["SCORE|SKEW|STOCK|m=ATM"]["median_abs"] < 0.5


def test_the_fit_reads_only_the_fit_part():
    # the market is at the model's IV on DAY (fit) and 1.5 x on NEXT (score): the fit sees no gap, so it adds nothing
    flat = {c: [b if b.session == DAY else s for b, s in zip(_market(c, 1.0), _market(c, 1.5))] for c in CALLS}
    got = ib.study_snapshot(_ctx(flat), DAY)
    assert got["surfaces"]["SHORT_DATED"]["STOCK"]["d"]["14-29"] == pytest.approx(0.0, abs=1e-3)
    assert got["level_error"]["SCORE|SHORT_DATED|STOCK"]["median"] == pytest.approx(
        got["level_error"]["SCORE|MODEL|STOCK"]["median"], abs=1e-3)


def _row(ctx, recorded, day, contract):
    entry_at = datetime.combine(day, time(9, 45), IST)
    entry = next(b.close for b in recorded if b.ts == entry_at)
    label = engine._trade(engine.REAL_OPTION, "minute", "XYZ", "INTRADAY_BREAKOUT", "CE", day, entry_at, entry,
                          entry * 0.8, [entry * 1.3], contract, [b for b in recorded if b.session == day], 1,
                          ctx.costs, ctx.labelling, ctx.lots, {}, entry_order=engine.MARKET)
    return {**label, "layer": engine.REAL_OPTION, "symbol": "XYZ", "family": "INTRADAY_BREAKOUT", "side": "CE",
            "session": day.isoformat(), "entry_at": entry_at.isoformat(), "planned_entry": entry,
            "expiry": EXPIRY.isoformat(), "strike": contract.strike, "contract": contract.tradingsymbol}


def test_every_trade_is_relabelled_per_candidate_by_part_with_the_gap_and_return_error():
    options = {c: _market(c) for c in CALLS}
    ctx = _ctx(options)
    otm = CALLS[-1]
    rows = [_row(ctx, options[otm], DAY, otm), _row(ctx, options[otm], NEXT, otm)]
    surfaces = ib.study_snapshot(ctx, DAY)["surfaces"]
    got = ib.study_trades(rows, ctx, surfaces, DAY)
    assert got["trades"] == 2 and got["reproduced"] == 2
    assert got["groups"]["SCORE|ALL"]["n"] == 1 and got["groups"]["ALL_SESSIONS|ALL"]["n"] == 2
    cell = got["groups"]["SCORE|STOCK"]
    for name in ("MODEL", *ib.CANDIDATES):
        assert cell[name]["per_trade_gap_rupees"] is not None and cell[name]["return_error_pct_points"]["n"] == 1
    # the market is the fitted smile: the skew candidate's premium path is the recorded one, the base model's is not
    assert abs(cell["SKEW"]["per_trade_gap_rupees"]) <= abs(cell["MODEL"]["per_trade_gap_rupees"])
    assert abs(cell["SKEW"]["return_error_pct_points"]["median"]) < 0.5


def _snap(level):
    return {"level_error": {k: {"n": 100, "median_abs": v} for k, v in level.items()}}


def _trades(gaps):
    return {"groups": {f"SCORE|{k}": {"n": n, **{m: {"per_trade_gap_rupees": g} for m, g in v.items()}}
                       for k, (n, v) in gaps.items()}}


def test_the_decision_rule_needs_a_smaller_gap_and_level_and_no_class_worse():
    level = {"SCORE|MODEL": 0.20, "SCORE|MODEL|INDEX": 0.10, "SCORE|MODEL|STOCK": 0.21,
             **{f"SCORE|{n}": 0.18 for n in ib.CANDIDATES},
             **{f"SCORE|{n}|STOCK": 0.19 for n in ib.CANDIDATES},
             "SCORE|SKEW|INDEX": 0.12, "SCORE|SHORT_DATED|INDEX": 0.09, "SCORE|BOTH|INDEX": 0.09,
             "SCORE|MODEL|INDEX|m=OTM": 0.10, "SCORE|SKEW|INDEX|m=OTM": 0.15}
    gaps = {"ALL": (700, {"MODEL": 180, "SKEW": 90, "SHORT_DATED": 100, "BOTH": 200}),
            "INDEX": (12, {"MODEL": 10, "SKEW": 50, "SHORT_DATED": 50, "BOTH": 5}),
            "STOCK": (688, {"MODEL": 180, "SKEW": 90, "SHORT_DATED": -100, "BOTH": 200})}
    got = ib.study_verdict(_snap(level), _trades(gaps))
    assert not got["SKEW"]["recommended"] and "INDEX level" in got["SKEW"]["failed"][0]   # a class got worse
    assert sorted(got["SKEW"]["worse_cells"]) == ["INDEX 10.0% -> 12.0%", "INDEX|m=OTM 10.0% -> 15.0%"]
    assert got["SHORT_DATED"]["recommended"]          # INDEX has < 20 held-out trades: its gap is not judged
    assert not got["BOTH"]["recommended"]             # the ALL gap grew
    assert "SHORT_DATED: RECOMMENDED" in ib.study_text(
        {"fit_end": DAY.isoformat(), "verdict": got,
         "snapshot": {"level_error": {}, "iv_gap_vol_points": {}, "surfaces": {n: {} for n in ib.CANDIDATES},
                      "fit_points": 0, "skipped": {}},
         "trades": {"groups": {}, "trades": 0, "reproduced": 0, "skipped": {}}})

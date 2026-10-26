"""R-113 few-but-solid study (26 Oct 2026): the levers (premium floor, session direction, market trend, own trend,
quality score + causal daily cap), Holm with earlier ledger trials, the selection rule and the measured re-costing, on
SIMULATED rows and bars (no replay cache, no Kite). The study reports; it never changes a rule."""
from __future__ import annotations

import json
from datetime import date, datetime, time, timedelta

from orchestrator.ideas.series import IST, Bar
from replay_lab.tools import high_conviction_study as hcs
from replay_lab.tools import study_common
from replay_lab.tools import target_exit_study as tes

DAY = "2026-10-21"
SPREADS = {"half_spread_pct": {"stock|20-50": {"median": 1.0, "n": 3}, "index|100-250": {"median": 0.12, "n": 3}},
           "underlyings": {"SBIN": {"spread_pct": 1.0, "oi_lots": 900, "contracts": 3},
                           "THIN": {"spread_pct": 2.5, "oi_lots": 80, "contracts": 3}}}


def at(hm: str, day: str = DAY) -> datetime:
    return datetime.combine(date.fromisoformat(day), time.fromisoformat(hm), IST)


def row(**kw) -> dict:
    base = {"session": DAY, "entry_at": at("10:00").isoformat(), "side": "CE", "entry": 30.0, "quality": 0.1,
            "session_side": "UP", "market_trend": "RANGE", "alignment": "ALIGNED", "net": 100.0, "net_x2": 50.0,
            "net_r": 0.1, "cost": 10.0, "reason": "T1", "symbol": "SBIN"}
    return {**base, **kw}


def test_each_lever_skips_with_its_reason():
    spec = hcs.VARIANTS["SO4 SO3 + Q"]
    assert hcs.passes(row(), spec) is None
    assert hcs.passes(row(entry=9.95), spec) == "premium below floor"
    assert hcs.passes(row(session_side="DOWN"), spec) == "against or no session direction"
    assert hcs.passes(row(session_side=None), spec) == "against or no session direction"
    assert hcs.passes(row(market_trend="TREND_DOWN"), spec) == "market daily trend against or unknown"
    assert hcs.passes(row(market_trend="UNAVAILABLE"), spec) == "market daily trend against or unknown"
    assert hcs.passes(row(side="PE", session_side="DOWN", market_trend="TREND_DOWN"), spec) is None
    assert hcs.passes(row(alignment="NEUTRAL"), spec) == "own trend not aligned"
    assert hcs.passes(row(quality=0.2), spec) == "quality score above the floor"
    assert hcs.passes(row(side="SELL", session_side="DOWN"), hcs.VARIANTS["SC3 SC2 BUY only"]) == "SELL side"
    assert hcs.passes(row(entry=1.0, quality=9.0), hcs.VARIANTS["SO0 baseline STAGED on L27"]) is None


def test_daily_cap_is_causal_first_ideas_of_the_day_not_the_best_of_the_day():
    rows = [row(entry_at=at("10:00").isoformat(), net=-1.0, quality=0.14),
            row(entry_at=at("10:05").isoformat(), net=-2.0, quality=0.10),
            row(entry_at=at("13:00").isoformat(), net=500.0, quality=0.01),        # later and better: still dropped
            row(session="2026-10-22", entry_at=at("09:50", "2026-10-22").isoformat(), net=7.0)]
    kept, skipped = hcs.apply(rows, hcs.VARIANTS["SO4 SO3 + Q"], {DAY, "2026-10-22"})
    assert [r["net"] for r in kept] == [-1.0, -2.0, 7.0]
    assert skipped == {"daily cap": 1}
    same_minute = [row(net=1.0, quality=0.14), row(net=2.0, quality=0.05), row(net=3.0, quality=0.12)]
    kept, _ = hcs.apply(same_minute, hcs.VARIANTS["SO4 SO3 + Q"], {DAY})
    assert sorted(r["net"] for r in kept) == [2.0, 3.0]                             # same minute: score order
    kept, _ = hcs.apply(rows, hcs.VARIANTS["NO3 D + M + first idea per day"], {DAY})
    assert [r["net"] for r in kept] == [-1.0]
    kept, _ = hcs.apply(rows, hcs.VARIANTS["SO1 L27 + P10 + D"], {"2026-10-22"})   # sessions outside the set: unused
    assert [r["net"] for r in kept] == [7.0]


def test_session_side_uses_only_closed_bars_against_the_first_open():
    day = date(2026, 10, 21)
    bars = [Bar(datetime.combine(day, time(9, 15), IST) + timedelta(minutes=5 * i), o, o, o, c, 0)
            for i, (o, c) in enumerate([(100, 101), (101, 99), (99, 104)])]
    assert hcs.session_side(bars, at("09:19")) is None                             # first bar not closed yet
    assert hcs.session_side(bars, at("09:20")) == "UP"
    assert hcs.session_side(bars, at("09:29")) == "DOWN"
    assert hcs.session_side(bars, at("09:30")) == "UP"
    assert hcs.session_side([], at("10:00")) is None


def test_holm_counts_earlier_trials_ranked_after_ours():
    got = study_common.holm({"a": 0.001, "b": 0.02, "c": None}, prior=97)
    assert got == {"a": 0.099, "b": 1.0, "c": None}                                 # m = 2 + 97 = 99
    assert study_common.holm({"a": 0.001, "b": 0.02}) == {"a": 0.002, "b": 0.02}    # no prior: unchanged rule


def test_selection_needs_trades_few_ideas_and_takes_the_best_lower_bound():
    def s(n, lo, exp, per_day):
        return {"n": n, "ci": (lo, lo + 100), "exp_net": exp, "ideas_per_day": {"mean": per_day}}
    variants = {"SO0 baseline STAGED on L27": s(5000, 50, 60, 9.0), "SO1 L27 + P10 + D": s(400, -10, 80, 2.0),
                "SO2 SO1 + M": s(400, 5, 40, 2.0), "SO3 SO2 + A": s(299, 90, 120, 1.0),
                "SO4 SO3 + Q": s(500, 30, 50, 3.5)}
    assert hcs.select("SO", variants) == "SO2 SO1 + M"
    assert hcs.select("SO", {"SO1 L27 + P10 + D": s(10, 1, 1, 1)}) is None


def test_option_row_recosts_at_the_measured_half_spread():
    costs = tes.study_config()[1]
    t = {"quantity": 750, "lot_size": 750, "entry": 30.0, "gross_rupees": 750 * 3.0, "t1": 33.0, "stop": 27.0,
         "symbol": "SBIN"}
    one = hcs.option_row(t, SPREADS, costs)
    two = hcs.option_row(t, SPREADS, costs, 2.0)
    assert one["gross"] == 2250.0 and one["net"] == round(one["gross"] - one["cost"], 2)
    assert two["cost"] > one["cost"] and 0 < one["quality"] < 1
    assert hcs.option_row({**t, "lot_size": None}, SPREADS, costs) is None


def test_cash_row_is_per_one_lakh_and_classes_follow_the_liquid_list():
    t = {"quantity": 50, "entry": 1000.0, "gross_rupees": 500.0, "cost_rupees": 60.0, "slippage_rupees": 50.0,
         "reward_rupees": 1000.0, "risk_rupees": 2000.0}
    got = hcs.cash_row(t)
    assert got["net"] == 880.0 and got["quality"] == 0.06                         # 440 on Rs 50,000 -> x2
    assert hcs.cash_row(t, 2.0)["net"] == 780.0
    liquid = {"SBIN"}
    assert hcs.class_of({"layer": "MODELLED", "family": "STAGED_BREAKOUT", "symbol": "SBIN"}, liquid) == "SO"
    assert hcs.class_of({"layer": "MODELLED", "family": "STAGED_BREAKOUT", "symbol": "THIN"}, liquid) is None
    assert hcs.class_of({"layer": "MODELLED", "family": "STAGED_BREAKDOWN", "symbol": "NIFTY"}, liquid) == "NO"
    assert hcs.class_of({"layer": "MODELLED", "family": "INTRADAY_BREAKOUT", "symbol": "SBIN"}, liquid) is None
    assert hcs.class_of({"layer": "EQUITY", "family": "PULLBACK", "symbol": "X"}, liquid) == "SC"


def test_load_rows_recosts_classifies_and_drops_incomplete_horizons(tmp_path, monkeypatch):
    day = date(2026, 10, 21)
    nifty = [Bar(datetime.combine(day, time(9, 15), IST) + timedelta(minutes=5 * i), 100, 100, 100, 100 + i, 0)
             for i in range(12)]
    monkeypatch.setattr(hcs, "_nifty_5m", lambda: {DAY: nifty})
    base = {"layer": "MODELLED", "interval": "5minute", "family": "STAGED_BREAKOUT", "side": "CE", "session": DAY,
            "entry_at": at("09:45").isoformat(), "quantity": 750, "lot_size": 750, "entry": 30.0,
            "gross_rupees": 2250.0, "t1": 33.0, "stop": 27.0, "symbol": "SBIN", "market_trend": "RANGE",
            "alignment": "ALIGNED", "exit_reason": "T1", "horizon_complete": True}
    lines = [base, {**base, "symbol": "THIN"}, {**base, "horizon_complete": False},
             {**base, "interval": "minute", "layer": "REAL_OPTION"}, {**base, "family": "INTRADAY_BREAKOUT"},
             {**base, "layer": "EQUITY", "interval": "15minute", "family": "BREAKOUT", "side": "BUY", "quantity": 100,
              "lot_size": None, "entry": 1000.0, "gross_rupees": 500.0, "cost_rupees": 60.0, "slippage_rupees": 50.0,
              "reward_rupees": 1000.0, "risk_rupees": 2000.0}]
    path = tmp_path / "trades.jsonl"
    path.write_text("\n".join(json.dumps(x) for x in lines) + "\n", encoding="utf-8")
    got = hcs.load_rows([path], SPREADS, tes.study_config()[1])
    assert {cls: {k: len(v) for k, v in by.items()} for cls, by in got.items()} == {
        "SO": {("MODELLED", "5minute"): 1, ("REAL_OPTION", "minute"): 1}, "SC": {("EQUITY", "15minute"): 1}}
    so = got["SO"][("MODELLED", "5minute")][0]
    assert so["session_side"] == "UP" and so["reason"] == "T1" and so["net_x2"] < so["net"] < so["gross"]
    assert got["SC"][("EQUITY", "15minute")][0]["net"] == 440.0                  # Rs 1 lakh notional already


def test_ledger_rows_cover_every_non_baseline_variant_per_scored_layer_and_the_cash_run_config():
    rows = hcs.ledger_rows("2026-10-26", "99b4472f5cb5")
    assert len(rows) == 4 * 3 + 3 * 3 + 4 * 1
    assert {r["ticket"] for r in rows} == {"R-113"} and not any("baseline" in r["variant"] for r in rows)
    assert {r["family"] for r in rows} == {"STAGED", "EQUITY"}
    assert {r["study"] for r in rows} == {"replay_lab.tools.high_conviction_study"}           # never "__main__"
    cfg = hcs.equity_config({"engine": {"families": ["STAGED_BREAKOUT"], "equity": {"universe": "total_market",
                                                                                  "bar_minutes": 15}}})
    assert cfg["engine"]["equity"] == {"universe": "fo", "bar_minutes": 15}
    assert cfg["engine"]["families"] == ["BREAKOUT", "PULLBACK"]

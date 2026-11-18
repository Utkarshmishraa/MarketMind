"""T-3715: the metrics pack (funnel, trade figures, session-relative breakdowns, the luck test against no-signal
controls) per family, side and option layer, in stats.json and the run's detail file. Report only: the existing
figures stay identical and the pack never enters the backtest fingerprint.

Fixed synthetic trades on fixed dates; no market data, no Kite, no orders.
"""
from __future__ import annotations

import copy
import json
from datetime import datetime

from backtest.core import closure, gate_store, metrics_pack, run_report, stats
from backtest.outcomes import MANAGED_EXIT

VALIDATION = {"reporting": {"min_n": 30}, "labelling": {"certify_exit": "t1_or_stop"}}
LAYER = "REAL_OPTION|minute"
DAYS = [f"2025-03-{d:02d}" for d in (3, 4, 5, 6, 7, 10, 11, 12, 13, 17, 18, 19, 20, 21, 24, 25, 26, 27, 28)]


def _trade(i: int, *, layer="REAL_OPTION", family="TRIAL_NIFTY_ORB60", side="CE", minute=20, iv=None,
           iv_source="MARKET") -> dict:
    day = DAYS[i % len(DAYS)]
    net = [1200.0, -800.0, 300.0, -500.0][i % 4]
    out = {"layer": layer, "interval": "minute", "family": family, "side": side, "symbol": "NIFTY",
           "session": day, "entry_at": f"{day}T09:{minute:02d}:00+05:30", "outcome": "T1_BEFORE_STOP" if net > 0
           else "STOP_FIRST", "net_rupees": net, "gross_rupees": net + 60.0, "cost_rupees": 60.0,
           "expiry": "2025-03-06", "regime": "TREND_UP" if i % 2 else "RANGE", "mae_r": round(0.1 * (i % 10), 2),
           "mfe_r": round(0.2 * (i % 10), 2), "exit_at": f"{day}T10:{(i % 50):02d}:00+05:30", "iv_source": iv_source,
           "contract": "NIFTY25MAR22500CE", "risk_rupees": 1000.0}
    if iv is not None:
        out["iv"] = iv
    return out


def _stats(trades: list[dict]) -> dict:
    return {"layers": {LAYER: {"development": {"from": DAYS[0], "to": DAYS[-1]}}, "MODELLED|5minute":
                       {"development": {"from": DAYS[0], "to": DAYS[-1]}}},
            "split": {"calibration_sessions": []},
            "not_evaluated": {"rows": [{"layer": "REAL_OPTION", "symbol": "NIFTY", "reason_code":
                                        "NO_POINT_IN_TIME_CATALOGUE", "sessions": 4}]}}


def _rejected() -> dict:
    rows = [{"layer": "REAL_OPTION", "interval": "minute", "family": "TRIAL_NIFTY_ORB60", "side": "CE",
             "symbol": "NIFTY", "reason_code": code} for code in ("BUSY_UNTIL", "BUSY_UNTIL",
                                                                   "PREMIUM_UNAVAILABLE_OR_STALE")]
    return metrics_pack.count_rejected(json.dumps(r) for r in rows)


def _pack(trades, **kw):
    return metrics_pack.build(trades, _rejected(), _stats(trades), VALIDATION, reps=200, **kw)


def test_funnel_counts_signals_entries_and_exclusions_by_reason():
    trades = [_trade(i) for i in range(40)] + [{**_trade(40), "net_rupees": None, "outcome": "NO_DATA"}]
    funnel = _pack(trades)["groups"]["TRIAL_NIFTY_ORB60|CE"][LAYER]["funnel"]
    assert funnel == {"signals": 44, "entries": 41, "priced": 40, "still_open": 0, "no_price": 1,
                      "excluded": {"BUSY_UNTIL": 2, "PREMIUM_UNAVAILABLE_OR_STALE": 1},
                      "not_tested_symbol_sessions": {"NO_POINT_IN_TIME_CATALOGUE": 4}}


def test_trade_figures_win_rate_average_win_loss_median_tails_excursions_and_time_held():
    o = _pack([_trade(i) for i in range(40)])["groups"]["TRIAL_NIFTY_ORB60|CE"][LAYER]["outcomes"]
    assert (o["n"], o["wins"], o["losses"]) == (40, 20, 20)
    assert o["net_win_rate"] == 0.5
    assert o["avg_win_rupees"] == 750.0 and o["avg_loss_rupees"] == -650.0
    assert o["expectancy_rupees"] == 50.0 and o["median_rupees"] == -100.0
    assert o["tail_p5_rupees"] == -800.0 and o["tail_p1_rupees"] == -800.0
    assert o["mae_r"] == {"n": 40, "p10": 0.09, "p50": 0.45, "p90": 0.81}
    assert o["mfe_r"]["p50"] == 0.9
    assert o["holding_minutes"]["n"] == 40 and o["holding_minutes"]["p50"] > 0


def test_under_min_n_counts_only_never_a_rate():
    cell = _pack([_trade(i) for i in range(10)])["groups"]["TRIAL_NIFTY_ORB60|CE"][LAYER]
    assert cell["outcomes"] == {"n": 10, "wins": 5, "losses": 5, "flat": 0, "counts_only": True}
    assert all(set(c) == {"n"} for c in cell["by"]["weekday"].values())
    assert cell["permutation"]["state"] == "TOO FEW TRADES"


def test_layers_are_never_mixed():
    trades = [_trade(i) for i in range(40)] + [{**_trade(i, layer="MODELLED"), "interval": "5minute"}
                                               for i in range(5)]
    group = _pack(trades)["groups"]["TRIAL_NIFTY_ORB60|CE"]
    assert group[LAYER]["outcomes"]["n"] == 40 and group["MODELLED|5minute"]["outcomes"]["n"] == 5
    assert "EQUITY|day" not in group


def test_time_of_day_is_session_relative_and_breakdowns_carry_n_and_expectancy():
    early = [_trade(i, minute=20) for i in range(40)]
    late = [{**_trade(i), "entry_at": f"{DAYS[i % len(DAYS)]}T15:00:00+05:30"} for i in range(40, 80)]
    by = _pack(early + late)["groups"]["TRIAL_NIFTY_ORB60|CE"][LAYER]["by"]
    assert by["time_of_day"]["0-30 min after the open"] == {"n": 40, "expectancy_rupees": 50.0}
    assert by["time_of_day"]["last 60 min before the close"]["n"] == 40
    assert by["sessions_to_expiry"]["expiry day"]["n"] > 0
    assert set(by["trend_regime"]) == {"RANGE", "TREND_UP"}
    assert sum(c["n"] for c in by["weekday"].values()) == 80


def test_iv_percentile_needs_a_recorded_iv_and_past_values_only():
    modelled = _pack([_trade(i, iv=0.12, iv_source="MODEL") for i in range(40)])
    assert modelled["groups"]["TRIAL_NIFTY_ORB60|CE"][LAYER]["by"]["iv_percentile"]["state"] == "NOT MEASURED"
    trades = [{**_trade(i, iv=0.10 + 0.001 * i), "entry_at": f"2025-03-{3 + i // 10:02d}T09:{20 + i % 10:02d}:00+05:30"}
              for i in range(60)]
    buckets = metrics_pack.iv_percentiles(trades)
    assert len(buckets) == 60 - metrics_pack.IV_MIN_HISTORY
    assert set(buckets.values()) == {"IV percentile 75-100"}   # each IV is above every earlier one


def test_permutation_against_no_signal_controls_is_seeded_and_labelled():
    trades = [_trade(i) for i in range(40)]
    a = _pack(trades)["groups"]["TRIAL_NIFTY_ORB60|CE"][LAYER]["permutation"]
    b = _pack(trades)["groups"]["TRIAL_NIFTY_ORB60|CE"][LAYER]["permutation"]
    assert a == b
    assert a["not_trading"]["label"] == "SIMULATED" and 0 < a["not_trading"]["p"] <= 1
    assert a["no_signal_entry"]["observed_mean_excess"] == 110.0   # net + the 60 cost per trade


def test_trial_families_get_the_pack():
    trades = [_trade(i, family=f) for f in ("TRIAL_NIFTY_ORB60", "TRIAL_NIFTY_GAPDOWN_GO", "TRIAL_BANKNIFTY_ST30")
              for i in range(40)]
    groups = _pack(trades)["groups"]
    for family in ("TRIAL_NIFTY_ORB60", "TRIAL_NIFTY_GAPDOWN_GO", "TRIAL_BANKNIFTY_ST30"):
        assert groups[f"{family}|CE"][LAYER]["permutation"]["no_signal_entry"]["state"] == "OK"


def test_managed_exit_judged_when_the_gate_judges_it():
    trades = [{**_trade(i), MANAGED_EXIT: {"outcome": "NEITHER", "net_rupees": 10.0, "gross_rupees": 70.0,
                                            "cost_rupees": 60.0, "exit_reason": "PLAN_EXIT"}} for i in range(40)]
    validation = {**VALIDATION, "labelling": {"certify_exit": MANAGED_EXIT, MANAGED_EXIT: {"enabled": True}}}
    pack = metrics_pack.build(trades, _rejected(), _stats(trades), validation, reps=50)
    assert pack["exit"] == MANAGED_EXIT
    assert pack["groups"]["TRIAL_NIFTY_ORB60|CE"][LAYER]["outcomes"]["expectancy_rupees"] == 10.0


def test_attach_adds_the_pack_and_keeps_every_existing_figure(tmp_path, monkeypatch):
    trades = [_trade(i) for i in range(40)]
    built = stats.build(trades, {"config_version": "t"}, {})
    before = copy.deepcopy(built)
    (tmp_path / "backtest").mkdir()
    (tmp_path / "backtest" / "trades.jsonl").write_text("".join(json.dumps(t) + "\n" for t in trades), "utf-8")
    stats.write(built, tmp_path / "backtest" / "stats.json")
    pack = metrics_pack.attach(built, tmp_path, {})
    written = json.loads((tmp_path / "backtest" / "stats.json").read_text("utf-8"))
    assert written.pop("metrics") == json.loads(json.dumps(pack))
    assert written == json.loads(json.dumps(before, default=str))


def test_run_output_writes_the_pack_into_the_detail_file(tmp_path):
    trades = [{**_trade(i), MANAGED_EXIT: {"outcome": "NEITHER", "net_rupees": 10.0 * (i % 3 - 1),
                                           "gross_rupees": 70.0, "cost_rupees": 60.0, "exit_reason": "PLAN_EXIT"}}
              for i in range(120)]   # the repository's validation.yaml judges the managed exit
    (tmp_path / "backtest").mkdir()
    (tmp_path / "backtest" / "trades.jsonl").write_text("".join(json.dumps(t) + "\n" for t in trades), "utf-8")
    built = stats.build(trades, {"config_version": "t"}, {})
    stats.write(built, tmp_path / "backtest" / "stats.json")
    out = run_report.RunOutput(tmp_path, {}, 0.0, clock=lambda: 1.0,
                               now=lambda: datetime.fromisoformat("2026-11-18T05:00:00+05:30"))
    out.finish(built, {}, 40, gate=False, out=lambda line: None)
    text = (tmp_path / "backtest" / run_report.DETAIL_FILE).read_text("utf-8")
    assert "Trade figures per strategy" in text and "won after costs" in text
    assert "luck test (simulated)" in text
    assert "metrics" in json.loads((tmp_path / "backtest" / "stats.json").read_text("utf-8"))
    assert "Trade figures per strategy" in run_report.report(built)


def test_the_pack_is_not_a_backtest_input():
    files = closure.import_closure(gate_store.CLOSURE_ROOTS, (), cut=gate_store.NOT_RESULT_INPUTS)
    assert "backtest/core/metrics_pack.py" not in files
    assert "backtest/core/metrics_pack.py" not in gate_store.IMPLEMENTATION_FILES

"""T-4336 stage 3 S2: the relaxed-floor comparison pairs a signal's relaxed trade with the baseline trade of the SAME signal only when the
contract differs, counts the signals only the relaxed run booked, and applies the pre-registered rule. SIMULATED trades; fails on the old
code (no such tool). The pinned holdout is never read."""
from __future__ import annotations

from datetime import date, timedelta

from backtest.tools import calibration_common as cc
from backtest.tools import calibration_expiry as ce


class EveryDay:
    def is_trading_day(self, d):
        return d.weekday() < 5


def t(symbol, session, r, contract, expiry, family="INTRADAY_44EMA_PULLBACK", side="CE", at="10:00"):
    return {"family": family, "symbol": symbol, "session": session, "entry_at": f"{session}T{at}:00+05:30", "side": side, "r": r, "contract": contract, "expiry": expiry}


def key(r):
    return ce.signal_key({**r, "entry_at": r["entry_at"]})


def test_a_signal_is_paired_only_when_the_contract_differs_and_the_rest_is_counted_apart():
    base_rows = [t("A", "2025-01-06", -0.5, "A JAN 100 CE", "2025-01-30"), t("B", "2025-01-06", 0.2, "B JAN 50 CE", "2025-01-30"),
                 t("C", "2025-01-06", 0.1, "C JAN 10 CE", "2025-01-30")]
    relaxed_rows = [t("A", "2025-01-06", 0.4, "A JAN 100 CE", "2025-01-30"),      # the same contract: identical, left out
                    t("B", "2025-01-06", 0.5, "B 09JAN25 50 CE", "2025-01-09"),    # a nearer expiry: paired, +0.3 R
                    t("D", "2025-01-06", -0.1, "D JAN 20 CE", "2025-01-09")]      # only the relaxed run booked it
    base = {key(r): {**r, "r": r["r"]} for r in base_rows}
    relaxed = {key(r): {**r, "r": r["r"]} for r in relaxed_rows}
    out = ce.pair(base, relaxed, EveryDay())
    assert out["same"] == 1 and len(out["pairs"]) == 1 and len(out["only_relaxed"]) == 1 and out["only_base"] == 1   # C was booked by the baseline only
    p = out["pairs"][0]
    assert p["symbol"] == "B" and abs(p["r"] - 0.3) < 1e-9 and p["left"] == 3       # 7, 8, 9 January: 3 sessions left


def summary(mean, n=300, lo=None, hi=None, p=0.001):
    return {"n": n, "mean_diff": mean, "ci95": [mean - 0.01 if lo is None else lo, mean + 0.01 if hi is None else hi], "p": p}


def test_a_looser_floor_is_proposed_only_when_both_spans_agree():
    good = {f: {"selection": summary(0.0), "confirmation": summary(0.0)} for f in ce.FLOORS}
    good[1] = {"selection": summary(0.08, p=0.0003), "confirmation": summary(0.05, p=0.001)}
    assert ce.decide(good)["verdict"] == "CHANGE_PROPOSED" and ce.decide(good)["floor"] == 1
    selection_only = {**good, 1: {"selection": summary(0.08, p=0.0003), "confirmation": summary(-0.02, p=0.4)}}
    assert ce.decide(selection_only)["verdict"] == "KEPT"
    flat = {f: {"selection": summary(0.001, p=0.8), "confirmation": summary(-0.002, p=0.7)} for f in ce.FLOORS}
    assert ce.decide(flat)["verdict"] == "FLAT"
    thin = {**flat, 2: {"selection": summary(0.0, n=50), "confirmation": summary(0.0)}}
    assert ce.decide(thin)["verdict"] == "INSUFFICIENT"


def test_the_floors_the_study_relaxes_are_below_the_live_value():
    import yaml
    live = yaml.safe_load(open(ce.CORE / "config" / "ideas.yaml", encoding="utf-8"))
    assert live["options"]["min_sessions_to_expiry"] == 3 and max(ce.FLOORS) < 3     # only looser floors are tried; 3 is the baseline
    assert live["option_levels"]["stock_min_sessions_to_expiry"] == live["option_levels"]["index_min_sessions_to_expiry"] == 3


def test_the_days_left_split_separates_the_expiry_day_trades():
    sessions = [(date(2025, 1, 6) + timedelta(days=i)).isoformat() for i in range(0, 5)]
    rows = [{"session": s, "r": 0.0, "r_relaxed": -0.5 if left <= 1 else 0.1, "left": left} for s, left in zip(sessions, (0, 1, 2, 2, 2))]
    sp = {"selection": sessions, "confirmation": []}
    out = ce.by_left(rows, sp, boot=200)
    assert out["0 or 1 session left"]["selection"]["n"] == 2 and out["2 or more sessions left"]["selection"]["n"] == 3
    assert out["0 or 1 session left"]["selection"]["mean_diff"] < 0 < out["2 or more sessions left"]["selection"]["mean_diff"]
    assert cc.TICKET.startswith("T-4336")

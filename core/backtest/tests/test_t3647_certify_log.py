"""T-3647 (owner 15 Nov 2026: every log the owner reads is user-understandable, raw detail in a debug file). Old code: the
certification job printed one raw line per gate cell ("TRIAL_NIFTY_ORB60 PE TREND_UP|NORMAL_VOL|AGAINST n=85 HOLD cert -
INSUFFICIENT_TRADES,T_STAT_BELOW_MIN,..."), 111 a night. Now a short summary in the verdict contract's words with the
counts; the per-cell table goes to certify-detail.txt beside gate_report.json. Fixed report data, no store."""
from __future__ import annotations

from backtest.core import certify, run_report


def _cell(family, regime, reasons, thresholds="HOLD", n=85):
    return {"family": family, "side": "PE", "regime_key": regime, "layer": "MODELLED|5minute", "evidence": "MODELLED",
            "n": n, "thresholds": thresholds, "reasons": reasons, "certification": None, "approval": None,
            "family_status": "UNPROVEN"}


REPORT = {
    "config_version": "72bfc1da01bc", "mode": "advisory",
    "certification": {"recorded": 0, "trials": 11797, "run_trials": 0, "fdr_trials": 0,
                      "pbo": {"state": "UNAVAILABLE", "reason": "no trial has per-block results"},
                      "trial_budget": {"over_budget": [{"family": "BREAKOUT", "year": 2026, "trials": 22, "budget": 15},
                                                       {"family": "EMA_CROSS", "year": 2026, "trials": 63, "budget": 15}]},
                      "cells": []},
    "cells": [_cell("TRIAL_NIFTY_ORB60", "TREND_UP|NORMAL_VOL|AGAINST",
                    ["INSUFFICIENT_TRADES", "T_STAT_BELOW_MIN", "T1_RATE_BELOW_MIN", "MODELLED_SCREEN_ONLY"]),
              _cell("TRIAL_NIFTY_ORB60", "TREND_UP|NORMAL_VOL|NEUTRAL",
                    ["INSUFFICIENT_TRADES", "INSUFFICIENT_SESSIONS", "T_STAT_BELOW_MIN", "T1_RATE_BELOW_MIN",
                     "MODELLED_SCREEN_ONLY"], n=8),
              _cell("INTRADAY_44EMA_PULLBACK", "RANGE|NORMAL_VOL|AGAINST",
                    ["MISSING_STAT", "T1_RATE_BELOW_MIN", "NEGATIVE_EXPECTANCY", "MISSING_STAT", "MODELLED_SCREEN_ONLY"]),
              _cell("BREAKOUT", "RANGE|HIGH_VOL|ALIGNED", [], thresholds="PASS")],
    "track_record": {"months": ["2026-06", "2026-07", "2026-08", "2026-09", "2026-10", "2026-11"],
                     "total": {"ELIGIBLE": {"n": 0, "net_rupees": 0, "expectancy": None},
                               "HOLD": {"n": 1898, "net_rupees": -985402, "expectancy": -519.18}}},
}


def test_the_owner_log_is_a_short_summary_in_words(tmp_path):
    lines = run_report.certify_lines(REPORT, tmp_path / "certify-detail.txt")
    assert lines == [
        "Certification: 4 setups (strategy, side and market type) checked against the backtest gate: 1 pass every"
        " check, 3 held; 0 also certified and owner approved.",
        "Most common reasons a setup is held: deciding layer is MODELLED (Black-Scholes premiums): a screen that can"
        " only hold (3 setups); T1-before-stop rate below the minimum (3 setups); too few regime-matched trades"
        " (2 setups); day-to-day results too uneven to trust (t statistic below the minimum) (2 setups); too few"
        " sessions with regime-matched trades (1 setup); and 2 other reasons.",
        "Holdout certification: 0 new results recorded; 11,797 trials so far.",
        "Warning only: 2 strategies tried more variants this year than the trial budget allows (names in the detail"
        " file).",
        "Track record of the last 6 months: passing setups 0 trades, net ₹0; held setups 1,898 trades, net −₹9,85,402.",
        f"Full detail: {tmp_path / 'certify-detail.txt'}"]
    text = "\n".join(lines)
    assert "|" not in text and "n=" not in text and "INSUFFICIENT_TRADES" not in text


def test_the_per_cell_table_goes_to_the_detail_file(tmp_path):
    report = {**REPORT, "report_file": str(tmp_path / "gate_report.json")}
    path = run_report.write_certify_detail(report, certify.format_report(report))
    assert path == tmp_path / "certify-detail.txt"
    detail = path.read_text(encoding="utf-8")
    assert "TRIAL_NIFTY_ORB60" in detail and "INSUFFICIENT_TRADES,INSUFFICIENT_SESSIONS" in detail
    assert run_report.write_certify_detail({**REPORT, "report_file": str(tmp_path / "missing" / "r.json")}, "x") is None
    lines = run_report.certify_lines(report, None)
    assert lines[-1] == "Full detail: not written (the data folder could not be written)."


def test_a_skipped_certification_and_no_cells_say_so():
    lines = run_report.certify_lines({"cells": [], "certification": {"status": "SKIPPED", "reason": "latest gate run is"
                                                                      " for another config version"}}, None)
    assert lines[0].startswith("Certification: 0 setups") and lines[1] == (
        "Holdout certification skipped: latest gate run is for another config version.")

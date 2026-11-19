"""Option buying study: the report files (owner 19 Nov 2026). A made-up table through ``features_report`` and a made-up stored-results folder through
``stored_report``: strict JSON out, every figure labelled, the small cell without a verdict."""
from __future__ import annotations

import gzip
import json
import math
from datetime import date, timedelta

import numpy as np

from backtest.research import option_buying_study as study
from backtest.research import pre_entry_features as pf


def _sessions(n):
    out, d = [], date(2022, 1, 3)
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d.isoformat())
        d += timedelta(days=1)
    return out


def _table(n_sessions=200, per=4, seed=4):
    rng = np.random.default_rng(seed)
    rows = []
    for s in _sessions(n_sessions):
        for i in range(per):
            side = "CE" if i % 2 == 0 else "PE"
            row = {"family": "INTRADAY_44EMA_PULLBACK", "layer": "MODELLED", "side": side, "session": s, "symbol": "X", "net_r": float(rng.normal(-0.2, 1.0)),
                   "gross_r": 0.0, "cost_r": 0.2, "entry_at": s + "T10:00:00+05:30", "regime": "RANGE"}
            for name, kind in pf.FEATURES.items():
                row[name] = float(rng.normal()) if kind == "num" else ("NA" if name == "event_day" else str(int(rng.integers(0, 3))))
            rows.append(row)
    return rows


def test_features_report_writes_strict_json_with_every_read_labelled(tmp_path):
    report = study.features_report(_table(), tmp_path, reps=50)
    text = (tmp_path / "r2-report.json").read_text(encoding="utf-8")
    parsed = json.loads(text, parse_constant=lambda c: (_ for _ in ()).throw(ValueError(c)))   # no NaN or Infinity anywhere
    cell = parsed["cells"]["44EMA|MODELLED|ALL"]
    assert cell["state"] == "OK" and cell["n"] == 800 and "UNCALIBRATED" in parsed["label"]
    reads = {r["feature"]: r for r in cell["reads"]}
    assert reads["event_day"]["state"] == "NOT_AVAILABLE"
    ok = reads["dist_ema44"]
    assert ok["net_r"]["q_by"] >= ok["net_r"]["q_bh"] and "r2_oos" in ok["win"]
    assert report["tests"]["tests"] > 20
    assert (tmp_path / "conditional-report.json").exists() and (tmp_path / "filters-report.json").exists()
    assert parsed["cells"]["44EMA|MODELLED|CE"]["n"] == 400


def test_stored_report_reads_a_results_folder_and_gives_the_small_cell_no_verdict(tmp_path):
    root = tmp_path / "data"
    bt = root / "backtest"
    bt.mkdir(parents=True)
    rows = []
    for i, s in enumerate(_sessions(400)):
        win = i % 3 == 0
        rows.append({"family": "F1", "layer": "MODELLED", "side": "CE", "interval": "5minute", "session": s, "symbol": "X", "entry_at": s + "T10:00:00+05:30",
                     "exit_at": s + "T11:00:00+05:30", "entry": 10.0, "risk_rupees": 1000.0, "net_rupees": 1500.0 if win else -1000.0,
                     "gross_rupees": 1700.0 if win else -800.0, "cost_rupees": 200.0, "slippage_rupees": 120.0, "exit_reason": "T1" if win else "STOP",
                     "mae_r": 0.5, "mfe_r": 1.0})
        rows.append({**rows[-1], "interval": "minute"})   # the 1-minute duplicate of the same signal: read once
    rows.append({"family": "SMALL", "layer": "REAL_OPTION", "side": "PE", "interval": "minute", "session": "2026-11-02", "symbol": "Y", "entry_at": "2026-11-02T10:00:00+05:30",
                 "entry": 5.0, "risk_rupees": 500.0, "net_rupees": 100.0, "gross_rupees": 150.0, "cost_rupees": 50.0, "slippage_rupees": 30.0})
    with gzip.open(bt / "trades.jsonl.gz", "wt", encoding="utf-8") as fh:
        for r in rows:
            fh.write(json.dumps(r) + "\n")
    with gzip.open(bt / "stats.json.gz", "wt", encoding="utf-8") as fh:
        fh.write(json.dumps({"split": {"holdout": {"from": "2024-08-29"}}}))
    with gzip.open(bt / "gate_report.json.gz", "wt", encoding="utf-8") as fh:
        fh.write(json.dumps({"certification": {}, "thresholds": {}, "cache_run": {"cells": 1}}))
    with gzip.open(bt / "trials.jsonl.gz", "wt", encoding="utf-8") as fh:
        fh.write("{}\n{}\n")
    report = study.stored_report(root, tmp_path, tmp_path / "out", None)
    big = report["cells"]["F1|MODELLED|CE"]
    assert report["rows_stored"] == 801 and report["rows_one_bar_basis"] == 401 and big["all"]["n"] == 400
    assert big["all"]["win_pct"] == 33.5   # 134 of the 400 sessions are wins
    assert big["cost_split"]["gross_r"] > 0 > big["all"]["mean_net_r"]   # a positive signal before costs, a loss after them
    assert report["cells"]["SMALL|REAL_OPTION|PE"]["all"]["state"] == "INSUFFICIENT_SAMPLE"
    assert report["program_trials_counted"] == 2
    parsed = json.loads((tmp_path / "out" / "stored-report.json").read_text(encoding="utf-8"))
    assert math.isfinite(parsed["cells"]["F1|MODELLED|CE"]["all"]["mean_net_r"])

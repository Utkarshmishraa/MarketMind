"""T-1154: the bounded parameter search runner. SIMULATED trades and premium paths only; nothing reads live data."""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta

import pytest

from backtest.tools import param_search as ps
from backtest.trial_ledger import read_rows
from shared.contracts.session_date import IST

FIXED_NOW = datetime(2026, 11, 2, 20, 0, tzinfo=IST)          # after the close: no change freeze
VALIDATION = {"split": {"holdout_fraction": 0.25, "calibration_sessions": [], "embargo_sessions": 1},
              "labelling": {"horizon_sessions": 1, "ambiguous_bar_rule": "stop_first"},
              "backtest_gate": {"fdr_q": 0.10, "pbo_max_groups": 4}, "promotion": {"min_fold_win_share": 0.5}}


def sessions(n: int) -> list[str]:
    out, d = [], date(2023, 1, 2)
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d.isoformat())
        d += timedelta(days=1)
    return out


def trade(session: str, symbol: str = "ABC", win: bool = True, family: str = "STAGED_BREAKDOWN") -> dict:
    entry_at = datetime.fromisoformat(f"{session}T10:30:00+05:30")
    return {"layer": "MODELLED", "interval": "5minute", "family": family, "side": "PE", "symbol": symbol,
            "session": session, "entry_at": entry_at.isoformat(), "entry": 100.0, "planned_entry": 100.0,
            "fill_basis": "NEXT_BAR_OPEN", "stop": 80.0, "t1": 115.0, "lot_size": 10, "contract": f"{symbol}X~MODEL",
            "strike": 100.0, "expiry": "2023-12-28", "iv": 0.3, "risk_rupees": 200.0, "cost_rupees": 10.0,
            "net_rupees": 0.0, "alignment": "ALIGNED", "market_trend": "TREND_DOWN", "horizon_sessions": 1,
            "managed_exit": {"plan_exit_at": f"{session}T15:15:00+05:30", "net_rupees": 0.0}, "_win": win}


def item(row: dict) -> dict:
    """A prepared item with a synthetic premium path: up through T1 (win) or down through the stop (loss)."""
    start = datetime.fromisoformat(row["entry_at"])
    path = [100, 104, 108, 112, 118, 124, 130] if row["_win"] else [100, 96, 90, 84, 78, 72, 70]
    bars = []
    for k, close in enumerate(path):
        ts = start + timedelta(minutes=5 * k)
        o = path[k - 1] if k else 100
        bars.append([int(ts.timestamp()), o, max(o, close), min(o, close), close])
    return {"key": f"{row['symbol']}|{row['entry_at']}", "row": ps.slim(row), "bars": bars}


def meta_of(dev: list[str]) -> dict:
    return {"dev_sessions": dev, "embargo": 1, "holdout_from": "2099-01-01", "trades_digest": "test"}


def run(items, meta, out, **kw):
    args = dict(family="STAGED_BREAKDOWN", side="PE", seed=7, max_trials=3, max_minutes=60, fold_sessions=8,
                costs=_costs(), ambiguous_rule="stop_first", now=lambda: FIXED_NOW, held=lambda now: False)
    args.update(kw)
    return ps.run_search(items, meta, out, **args)


def _costs():
    from option_charges import load_costs
    return load_costs()


def test_reader_drops_holdout_and_prepare_never_loads_holdout_bars(tmp_path):
    days = sessions(40)
    path = tmp_path / "trades.jsonl"
    rows = [trade(s) for s in days] + [trade(days[-1], symbol="ONLYHOLDOUT")]
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    split = ps.read_split_trades(path, "STAGED_BREAKDOWN", "PE", VALIDATION)
    dev = set(split["dev_sessions"])
    assert split["rows"] and all(r["session"] in dev for r in split["rows"])
    assert split["holdout_from"] > max(dev) and split["dropped_not_development"] >= 10
    assert "ONLYHOLDOUT" not in {r["symbol"] for r in split["rows"]}
    asked = []

    def loader(symbol):
        asked.append(symbol)
        return {}
    ps.prepare(split["rows"], loader, 0.065, dev_sessions=split["dev_sessions"])
    assert asked == ["ABC"]                                       # the holdout-only underlying is never loaded
    with pytest.raises(ValueError, match="not a development session"):
        ps.prepare([trade(days[-1])], loader, 0.065, dev_sessions=split["dev_sessions"])


def test_t3862_prepare_runs_premium_bars_on_the_real_contract_type():
    # 17 Nov 2026 00:36: every INTRADAY_44EMA_PULLBACK search crashed "'types.SimpleNamespace' object has no attribute
    # 'expiry_at'": contract_of built a stand-in while premium_bars asks the contract for its expiry instant. Two trades
    # (CE and PE) on real 5-minute bars go through premium_bars and expiry_week_cut.
    from shared.contracts.bar import Bar
    from shared.contracts.option_contract import Contract
    days = ("2026-11-02", "2026-11-03")
    rows = []
    for side, day in zip(("CE", "PE"), days):
        r = trade(day, symbol="RELIANCE", family="INTRADAY_44EMA_PULLBACK")
        rows.append({**r, "side": side, "expiry": "2026-11-24", "strike": 1500.0, "contract": f"RELIANCE {side}~MODEL"})
    assert isinstance(ps.contract_of(rows[0]), Contract)
    assert ps.contract_of(rows[0]).expiry_at() == datetime(2026, 11, 24, 15, 30, tzinfo=IST)

    def loader(symbol):
        start = {d: datetime.fromisoformat(f"{d}T09:15:00+05:30") for d in days}
        return {date.fromisoformat(d): [Bar(start[d] + timedelta(minutes=5 * k), 1500 + k, 1502 + k, 1499 + k, 1501 + k,
                                            1000) for k in range(75)] for d in days}
    items = ps.prepare(rows, loader, 0.065, dev_sessions=list(days))
    assert [i["row"]["session"] for i in items] == list(days)
    assert all(i["bars"] and all(b[4] > 0 for b in i["bars"]) for i in items)


def test_label_reuses_the_managed_exit_and_moves_levels():
    win, loss = item(trade("2023-03-01", win=True)), item(trade("2023-03-02", win=False))
    base = dict(ps.BASELINE)
    assert ps.label(win, base, _costs(), "stop_first") > 0 > ps.label(loss, base, _costs(), "stop_first")
    costs = _costs()
    at_t1 = ps.label(win, {**base, "partial_at_t1": 1.0}, costs, "stop_first")       # all out at T1 115 = 0.75 R
    far = ps.label(win, {**base, "t1_r": 2.0, "partial_at_t1": 1.0}, costs, "stop_first")   # 140 never trades:
    assert 0.3 < at_t1 < 0.75 and 0.9 < far < 1.5                                       # out at the last close 130
    wide = ps.label(loss, {**base, "stop_mult": 1.5}, costs, "stop_first")              # stop 70: -1 R of 30
    assert -1.5 < wide < -1.0 and ps.label(loss, {**base, "earliest_min": 60}, costs, "stop_first") is not None
    assert not ps.admitted(loss["row"], {**base, "earliest_min": 90})                 # 10:30 entry = open + 75 min
    assert ps.admitted(loss["row"], {**base, "market": 3})                           # PE in TREND_DOWN: with trend
    assert not ps.admitted({**loss["row"], "market_trend": "TREND_UP"}, {**base, "market": 2})   # counter-trend


def test_resume_after_interruption_runs_each_variant_once(tmp_path, monkeypatch):
    days = sessions(40)
    items = [item(trade(s, win=k % 3 != 0)) for k, s in enumerate(days)]
    calls = []
    real = ps.evaluate
    monkeypatch.setattr(ps, "evaluate", lambda its, v, *a: calls.append(ps._hash(v)) or real(its, v, *a))
    first = run(items, meta_of(days), tmp_path)
    assert first["done"] == 3
    second = run(items, meta_of(days), tmp_path)                  # "interrupted" after 3: the next run resumes
    assert second["skipped_resume"] == 3 and second["done"] == 3
    rows = read_rows(tmp_path / "trials.jsonl")
    assert len({r["trial_id"] for r in rows}) == 6 == len(rows) and len(set(calls)) == len(calls) == 6
    assert rows[0]["variant"] == ps.BASELINE                       # the rule in force is always trial 1
    assert all(v in ps.SPACE[k] for r in rows for k, v in r["variant"].items())   # only declared values vary


def test_every_attempt_is_recorded_failed_and_cancelled_too(tmp_path, monkeypatch):
    days = sessions(40)
    items = [item(trade(s)) for s in days]
    n = {"eval": 0, "clock": 0}
    real = ps.evaluate

    def flaky(its, v, *a):
        n["eval"] += 1
        if n["eval"] == 2:
            raise RuntimeError("synthetic failure")
        return real(its, v, *a)

    def freeze(now):
        n["clock"] += 1
        return n["clock"] > 3                                     # the freeze begins before the third variant
    monkeypatch.setattr(ps, "evaluate", flaky)
    got = run(items, meta_of(days), tmp_path, max_trials=10, held=freeze)
    rows = read_rows(tmp_path / "trials.jsonl")
    statuses = [r["status"] for r in rows]
    assert statuses == ["DONE", "FAILED", "CANCELLED"] and got["cancelled"] == 1
    assert "synthetic failure" in rows[1]["reason"] and "freeze" in rows[2]["reason"]
    again = run(items, meta_of(days), tmp_path, max_trials=1)    # resume: FAILED stays settled, CANCELLED is retried
    rows = read_rows(tmp_path / "trials.jsonl")
    assert again["skipped_resume"] == 2 and rows[-1]["status"] == "DONE" and rows[-1]["trial_id"] == rows[2]["trial_id"]


def test_refuses_freeze_duplicate_launch_and_config_writes(tmp_path):
    days = sessions(40)
    items = [item(trade(s)) for s in days]
    with pytest.raises(ps.Refused, match="change freeze"):
        run(items, meta_of(days), tmp_path, held=lambda now: True)
    (tmp_path / ".search.lock").write_text("123")
    with pytest.raises(ps.Refused, match="another search"):
        run(items, meta_of(days), tmp_path)
    with pytest.raises(ps.Refused, match="inside"):
        ps.check_out_dir(ps.CONFIG_DIR / "search", None)
    with pytest.raises(ps.Refused, match="inside"):
        ps.check_out_dir(tmp_path / "data" / "x", tmp_path / "data")
    assert not (tmp_path / "trials.jsonl").exists()               # nothing ran, nothing was written


def test_report_scores_folds_and_walk_forward_selection_out_of_sample(tmp_path, monkeypatch):
    days = sessions(40)
    items = [item(trade(s)) for s in days]
    monkeypatch.setattr(ps, "evaluate", lambda its, v, *a: {
        "blocks": {"warmup": [50, 5.0 if v == ps.BASELINE else -5.0], "f0": [40, 2.0], "f1": [40, 4.0], "f2": [40, -1.0]},
        "unlabelled": 0, "moments": {"n": 60, "mean": 0.02, "sd": 0.5, "skew": 0.0, "kurt": 3.0}})
    run(items, meta_of(days), tmp_path, max_trials=4)
    rep = ps.report(tmp_path, "STAGED_BREAKDOWN", "PE", min_trades=40, min_fold_trades=30, validation=VALIDATION)
    assert rep["folds"] == ["f0", "f1", "f2"] and rep["done"] == 4 and rep["attempts"] == 4
    assert rep["baseline"]["objective_r"] == round((0.05 + 0.1 - 0.025) / 3, 4)
    wf = rep["walk_forward_selection"]["folds"]
    assert wf[0]["chosen"] == rep["baseline"]["trial_id"]         # chosen on the warm-up block only
    assert [w["oos_r"] for w in wf] == [0.05, 0.1, -0.025]
    assert all(x["status"] == "NOT_PROVEN" for x in rep["top"])  # no variant beats the rule in force


def test_prepare_on_workers_gives_the_same_items_in_the_same_order_and_says_how_many_workers(capsys):
    # Owner 17 Nov 2026 22:25: the research loop prepared 236 underlyings on one CPU of 16 for an hour. With workers the
    # underlyings are prepared in a forked pool; the items are identical and in the same symbol order.
    from shared.contracts.bar import Bar
    days = ("2026-11-02", "2026-11-03")
    rows = []
    for symbol in ("RELIANCE", "INFY", "TCS", "SBIN", "ITC"):
        for side, day in zip(("CE", "PE"), days):
            r = trade(day, symbol=symbol, family="INTRADAY_44EMA_PULLBACK")
            rows.append({**r, "side": side, "expiry": "2026-11-24", "strike": 1500.0, "contract": f"{symbol} {side}~MODEL"})

    def loader(symbol):
        start = {d: datetime.fromisoformat(f"{d}T09:15:00+05:30") for d in days}
        base = 1500 + 10 * len(symbol)
        return {date.fromisoformat(d): [Bar(start[d] + timedelta(minutes=5 * k), base + k, base + 2 + k, base - 1 + k,
                                            base + 1 + k, 1000) for k in range(75)] for d in days}
    one = ps.prepare(rows, loader, 0.065, dev_sessions=list(days))
    many = ps.prepare(rows, loader, 0.065, dev_sessions=list(days), workers=3)
    assert many == one and len(one) == 10
    assert [i["row"]["symbol"] for i in many] == sorted(i["row"]["symbol"] for i in many)
    err = capsys.readouterr().err
    assert "prepare: 5 underlyings on 1 worker(s)" in err and "prepare: 5 underlyings on 3 worker(s)" in err
    assert "prepare 5/5 underlyings" in err


def test_the_search_on_workers_writes_the_same_ledger_as_one_worker(tmp_path):
    # Owner 17 Nov 2026 22:35 ("restart it with required power"): the research loop's search evaluated its variants one
    # by one on one CPU. With workers they run a batch at a time in a forked pool; the ledger rows (trial ids, order,
    # results) are the same as with one worker, and the trial count still stops at max_trials.
    days = sessions(40)
    items = [item(trade(s, win=k % 3 != 0)) for k, s in enumerate(days)]
    one = run(items, meta_of(days), tmp_path / "one", max_trials=7)
    many = run(items, meta_of(days), tmp_path / "many", max_trials=7, workers=3)
    assert one["done"] == many["done"] == 7

    def rows(folder):
        return [(r["trial_id"], r["status"], json.dumps(r.get("result"), sort_keys=True))
                for r in read_rows(folder / "trials.jsonl")]
    assert rows(tmp_path / "many") == rows(tmp_path / "one")

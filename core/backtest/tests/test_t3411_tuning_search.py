"""T-3411: the pre-registered day-candle tuning grid as research library rows (backtest.tools.t3411_tuning_search). SIMULATED bars only."""
from __future__ import annotations

import json
import math
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

from backtest import research_rules as rr
from backtest.core.data import Bar
from backtest.tools import once_confirm as oc
from backtest.tools import t3411_tuning_search as tune

IST = timezone(timedelta(hours=5, minutes=30))


def wave(start: date, n: int) -> list:
    out, d = [], start
    while len(out) < n:
        if d.weekday() < 5:
            c = 100 + 8 * math.sin(len(out) / 6.0) + 0.02 * len(out)
            out.append(Bar(datetime(d.year, d.month, d.day, tzinfo=IST), c, c * 1.01, c * 0.99, c, 1000))
        d += timedelta(days=1)
    return out


def test_every_pre_registered_row_is_in_the_library_and_counts_the_whole_grid():
    registry = rr.load_registry()
    rows = {r["name"]: r for r in registry["rules"] if r["detector"].startswith(tune.MODULE + ":")}
    assert sorted(rows) == sorted(tune.SPECS) and len(rows) == 16
    assert all(r["status"] == rr.STATUS and r["timeframe"] == "day" for r in rows.values())
    for r in rows.values():
        tune.check_row(r)
    sets = sum(len(v) for v in tune.PREREG["sets"].values())
    assert sets == tune.PREREG["counts"]["parameter_sets"] == 97
    got = tune.total_tries(registry)
    assert got["development"] == sets * 2 * 2 * 3 * 4            # each set in an index and a stock row x sides x market types x holds
    assert got["forward"] == got["development"] // 4


def test_the_selection_run_stops_at_2021_and_scores_the_control_beside_it():
    bars = wave(date(2021, 1, 1), 400)
    inp = rr.RuleInput("NIFTY 50", bars, market_type=lambda d: "RANGE")
    events = tune.tune_rsi_index(inp)
    assert events and max(e["signal_day"] for e in events) <= "2021-12-31"
    assert {e["line"].split("|")[0] for e in events if e["reading"] != tune.COMPARE} <= set(tune.PREREG["sets"]["RSI"])
    control = [e for e in events if e["reading"] == tune.COMPARE]
    assert control and all(e["line"].startswith("control|") for e in control)
    forward = tune.tune_rsi_index(rr.RuleInput("NIFTY 50", bars, first_signal=date(2022, 1, 3), readings="primary",
                                                market_type=lambda d: "RANGE"))
    assert forward and min(e["signal_day"] for e in forward) >= "2022-01-03"
    assert all(e["reading"] == rr.PRIMARY for e in forward)    # no control and no neighbour hold forward


def test_the_symbol_holdout_is_stable_and_keeps_the_indexes():
    assert tune.tuned("NIFTY 50") and tune.tuned("NIFTY BANK")
    names = [f"S{i:03d}" for i in range(1000)]
    held = [n for n in names if not tune.tuned(n)]
    assert 0.25 < len(held) / len(names) < 0.35 and held == [n for n in names if not tune.tuned(n)]


def _line(n, mean, t, others):
    return {rr.PRIMARY: {"all": {"n": n, "mean": mean, "t": t}}, **{f"hold {i}": {"all": {"mean": m}} for i, m in enumerate(others)}}


def test_a_confirm_run_reads_only_its_picks_primary_hold_from_2022():
    """Fails on the old code: the T-3411 rows had no confirmation step (the detector ignored the picks and kept the selection span)."""
    bars = wave(date(2021, 1, 1), 600)
    kind = lambda d: "RANGE"   # noqa: E731
    sel = tune.tune_rsi_index(rr.RuleInput("NIFTY 50", bars, market_type=kind))
    line = next(e["line"] for e in sel if e["reading"] == rr.PRIMARY)
    conf = tune.tune_rsi_index(rr.RuleInput("NIFTY 50", bars, params={oc.CONFIRM_KEY: [line]}, market_type=kind))
    assert conf and min(e["signal_day"] for e in conf) >= "2022-01-01"
    assert {e["line"] for e in conf} == {line} and {e["reading"] for e in conf} == {rr.PRIMARY}


def test_the_pick_takes_the_pre_registered_top_3_only():
    lines = {"a": _line(40, 0.1, 2.5, [0.05, 0.02, 0.01]), "b": _line(40, 0.2, 3.1, [0.1, -0.01, 0.1]),   # b: a neighbour loses
             "c": _line(20, 0.3, 4.0, [0.1, 0.1, 0.1]), "d": _line(50, 0.05, 1.2, [0.01, 0.01, 0.01]),    # c: n < 30
             "e": _line(60, 0.1, 2.9, [0.1, 0.1, 0.1]), "f": _line(70, 0.1, 1.0, [0.1, 0.1, 0.1])}
    assert tune.PREREG["pick"]["top"] == 3 and oc.pick(lines, tune.CONFIRMATION.pick_rule) == ["e", "a", "d"]


def test_a_row_is_confirmed_once_and_the_read_is_recorded_first(tmp_path, monkeypatch):
    from backtest import trial_ledger
    from backtest.core import holdout_once
    ledger, trials = tmp_path / "holdout_spent.jsonl", tmp_path / "trials.jsonl"
    row = {"name": "TUNE_RSI_INDEX", "ticket": "T-3411", "params": {}}
    assert oc.confirm(tune.CONFIRMATION, row, None, {}, {}, date(2026, 11, 20), tmp_path, trials, ledger)["state"] == "NO_PICK"
    assert not ledger.exists(), "no pick: nothing read, nothing spent"
    seen = {}

    def run(run_row, inputs):   # the READ is in the ledger before any confirmation bar is scored
        seen["reads"] = len(holdout_once.ledger_rows(ledger))
        seen["picks"] = run_row["params"][oc.CONFIRM_KEY]
        return []
    data = SimpleNamespace(development={"2022-01-03", "2024-03-28"}, nifty_daily=lambda: [])
    monkeypatch.setattr(rr, "rule_symbols", lambda r, d: ["NIFTY 50"])
    monkeypatch.setattr(rr, "development_input", lambda r, d, s: None)
    monkeypatch.setattr(rr, "run_events", run)
    monkeypatch.setattr(rr, "_members", lambda d, s, ev: ev)
    monkeypatch.setattr(rr, "rule_version", lambda r: "v1")
    monkeypatch.setattr(trial_ledger, "register", lambda rows, path: seen.setdefault("tries", rows))
    picks = {k: _line(60 + i, 0.1, 3.0 - i / 10, [0.1, 0.1, 0.1]) for i, k in enumerate("abcd")}
    body = oc.confirm(tune.CONFIRMATION, row, data, {}, picks, date(2026, 11, 20), tmp_path, trials, ledger)
    assert body["state"] == "OK" and body["picks"] == ["a", "b", "c"] == seen["picks"] and seen["reads"] == 1
    assert len(seen["tries"]) == 3 and (tmp_path / "tuning_confirm" / "TUNE_RSI_INDEX.json").exists()
    again = oc.confirm(tune.CONFIRMATION, row, data, {}, picks, date(2026, 11, 21), tmp_path, trials, ledger)
    assert again["state"] == "REFUSED" and "2026-11-20" in again["reason"]
    rows = holdout_once.ledger_rows(ledger)
    assert len(rows) == 1 and "T3411_CONFIRM|TUNE_RSI_INDEX" in json.dumps(rows)

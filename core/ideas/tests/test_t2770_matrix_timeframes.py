"""T-2770 (owner 5 Nov: "are we still only backtesting 5 minute?"): the nightly research loop runs the pre-registered
strategy matrix one timeframe slice at a time (5m, 15m, 30m, 60m, daily), least recently run first, inside its night
budget and resumable; every variant is registered once per pre-registration version; the slice's rows carry their
timeframe and the live families' re-sampled rows are marked. Fixed clocks, fake slices. Fails on the old code: the loop
had no matrix step (5-minute live families only)."""
from __future__ import annotations

import json
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

from backtest import trial_ledger
from backtest.tools import strategy_matrix_study as sm
from ideas import research_loop as rl
from ideas.ideas.series import IST, Bar

NOW = datetime(2026, 11, 4, 20, 0, tzinfo=timezone(timedelta(hours=5, minutes=30)))


class Clock:
    """A monotonic clock each slice advances by its own minutes."""
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


def _report(tf: str, names: list[str], live: bool = False) -> dict:
    m = {"trades": 40, "mean_net_r": 0.05, "mean_net_r_ci95": [-0.02, 0.1], "win_rate": 0.4}
    return {"label": sm.LABEL, "windows": {"range": ["2016-10-18", "2024-04-24"]}, "dsr_trials": 700, "pbo": None,
            "prereg": sm.PREREG.name, "timeframes": [tf],
            "variants": {n: {"instrument": "NIFTY BANK", "family": "LIVE STAGED_BREAKOUT CE" if live else "ST",
                             "timeframe": tf, "filters": [], "vehicle": "ATM", "owner_rules": [], "live_family": live,
                             "status": "PROMISING", "positive_years": 0.6, "worst_year": -0.1, "dsr": {"dsr": 0.4},
                             "selection": m, "oos": m} for n in names}}


def _slices(clock: Clock, minutes: dict, calls: list):
    def run_slice(tf, out):
        calls.append(tf)
        clock.t += 60.0 * minutes.get(tf, 10)
        return _report(tf, [f"NIFTY BANK|ST(7,4)|{tf}"])
    return run_slice


def _night(session, history, tmp_path, clock, minutes, calls, budget, held=lambda now: False, register=None):
    return rl.matrix_step(session=session, history=history, out_dir=tmp_path / session, max_minutes=budget,
                          run_slice=_slices(clock, minutes, calls), register=register, monotonic=clock,
                          now=lambda: NOW, held=held)


def test_timeframes_run_least_recently_first_inside_the_budget_and_resume_next_night(tmp_path):
    clock, calls = Clock(), []
    minutes = {"5m": 30, "15m": 25, "30m": 20, "60m": 15, "D": 10}
    first = _night("2026-11-04", [], tmp_path, clock, minutes, calls, budget=60)
    states = {r["timeframe"]: r["state"] for r in first["timeframes"]}
    # no history: the first two fit (30 + 25 of 60 min); the 30m slice has no record yet, so it starts with 5 min
    # left; after it the budget is gone
    assert calls == ["5m", "15m", "30m"] and states["60m"] == states["D"] == "WAITING_BUDGET"
    assert all(r["minutes"] == minutes[r["timeframe"]] for r in first["timeframes"] if r["state"] == "DONE")
    history = [{"session": "2026-11-04", "matrix": first}]
    assert rl.plan_timeframes(history)[:2] == ["60m", "D"]            # never run first
    calls.clear()
    second = _night("2026-11-05", history, tmp_path, clock, minutes, calls, budget=30)
    assert calls == ["60m", "D"]                                       # 15 + 10 of 30: the rest wait
    assert [r["timeframe"] for r in second["timeframes"] if r["state"] == "WAITING_BUDGET"] == ["5m", "15m", "30m"]


def test_a_short_budget_still_runs_one_slice_a_night_and_rotates(tmp_path):
    clock, calls = Clock(), []
    minutes = {tf: 50 for tf in rl.MATRIX_TIMEFRAMES}
    history: list = []
    for k in range(5):
        body = _night(f"2026-11-{4 + k:02d}", history, tmp_path, clock, minutes, calls, budget=20)
        assert sum(1 for r in body["timeframes"] if r["state"] == "DONE") == 1
        history.insert(0, {"session": f"2026-11-{4 + k:02d}", "matrix": body})
    assert sorted(calls) == sorted(rl.MATRIX_TIMEFRAMES)               # each timeframe once in five short nights


def test_the_change_freeze_stops_the_matrix(tmp_path):
    clock, calls = Clock(), []
    body = _night("2026-11-04", [], tmp_path, clock, {}, calls, budget=60, held=lambda now: True)
    assert calls == [] and {r["state"] for r in body["timeframes"]} == {"STOPPED_FREEZE"}


def test_slice_rows_carry_the_timeframe_and_variants_are_registered_once(tmp_path):
    ledger, register = tmp_path / "trials.jsonl", tmp_path / "register.jsonl"
    names = [sm.VARIANTS[0], "NIFTY BANK|ST(7,4)|30m", "LIVE|STAGED_BREAKOUT CE|30m"]
    already = rl.matrix_trial_rows(["NIFTY BANK|ST(7,4)|30m"], "2026-11-04", "v1")
    trial_ledger.append_jsonl(register, already)                       # in the committed register already
    rows = rl.matrix_trial_rows(names, "2026-11-05", "v1")
    assert [r["variant"] for r in rows] == names[1:]                   # the reference is not a trial
    assert rl.register_matrix_trials(rows, ledger, register) == 1      # only the live row is new
    assert rl.register_matrix_trials(rows, ledger, register) == 0      # a later night adds nothing
    assert rl.register_matrix_trials(rl.matrix_trial_rows(names, "2026-11-06", "v2"), ledger, register) == 0   # a re-run
    assert trial_ledger.read_rows(ledger)[0]["variant"] == "LIVE|STAGED_BREAKOUT CE|30m"

    clock, got = Clock(), []
    body = rl.matrix_step(session="2026-11-05", history=[], out_dir=tmp_path / "m", max_minutes=600,
                          run_slice=lambda tf, out: _report(tf, ["LIVE|STAGED_BREAKOUT CE|" + tf], live=True),
                          register=lambda n: got.append(n) or len(n), monotonic=clock, now=lambda: NOW,
                          held=lambda now: False)
    done = [r for r in body["timeframes"] if r["state"] == "DONE"]
    assert len(done) == 5 and len(got) == 5
    row = done[0]["rows"][0]
    assert set(row) >= {"variant", "timeframe", "status", "live_family", "selection", "oos"}
    assert row["timeframe"] == done[0]["timeframe"] and row["live_family"] is True
    assert json.loads((tmp_path / "m" / done[0]["timeframe"] / "strategy_matrix_card.json").read_text())["layer"] == "MODELLED"


def test_a_failed_slice_is_recorded_and_the_others_run(tmp_path):
    clock = Clock()

    def run_slice(tf, out):
        if tf == "15m":
            raise RuntimeError("boom")
        return _report(tf, [f"X|ST(7,4)|{tf}"])
    body = rl.matrix_step(session="2026-11-05", history=[], out_dir=tmp_path, max_minutes=600, run_slice=run_slice,
                          monotonic=clock, now=lambda: NOW, held=lambda now: False)
    states = {r["timeframe"]: r["state"] for r in body["timeframes"]}
    assert states["15m"] == "FAILED" and sum(1 for s in states.values() if s == "DONE") == 4


# ── the live families re-sampled by timeframe ──────────────────────────────────────────────────────────────────────
def _bars(day: date, n=75):
    out = []
    for k in range(n):
        c = 100 + 0.1 * k
        out.append(Bar(datetime.combine(day, time(9, 15), IST) + timedelta(minutes=5 * k), c - 0.1, c + 0.05,
                       c - 0.15, c, 0))
    return out


def test_a_live_signal_is_decided_at_the_close_of_the_completed_higher_bar_that_contains_it():
    days = [date(2026, 10, 5) + timedelta(days=i) for i in range(3)]
    d = sm.build_data([b for x in days for b in _bars(x)], {x.isoformat() for x in days}, 60)
    p = sm.load_prereg()["params"]
    entry = datetime.combine(days[2], time(10, 5), IST)               # decision bar 10:00-10:05
    entries = [(entry.isoformat(), "STAGED_BREAKOUT", "CE")]
    i_entry = d.ts.index(entry)
    five = sm.live_signals(d, entries, "STAGED_BREAKOUT", "CE", "5m", p)
    assert [s.i for s in five] == [i_entry - 1]                        # 5m: the decision bar itself
    thirty = sm.live_signals(d, entries, "STAGED_BREAKOUT", "CE", "30m", p)
    assert len(thirty) == 1 and d.close_time(thirty[0].i) == time(10, 15)   # the 09:45-10:15 bar's close
    assert thirty[0].side == 1 and thirty[0].stop < d.c[thirty[0].i]
    assert sm.live_signals(d, entries, "STAGED_BREAKDOWN", "PE", "30m", p) == []
    assert sm.live_name("STAGED_BREAKOUT", "CE", "30m") == "LIVE|STAGED_BREAKOUT CE|30m"


def test_the_live_prereg_names_the_timeframes_and_stays_research():
    lp = sm.load_prereg(sm.LIVE_PREREG)
    assert lp["timeframes"] == ["5m", "15m", "30m", "60m"] and "RESEARCH" in lp["label"] and "MODELLED" in lp["label"]
    assert sm.tf_key("daily") == "D" and sm.tf_key("30m") == "30m"


# ── the by-timeframe rows the Tuning and Performance cards read ──────────────────────────────────────────────────
def test_by_timeframe_rows_prefer_the_newest_night_then_the_committed_study_and_keep_every_live_row(tmp_path):
    from backtest import study_results as sr
    from ideas import tuning_progress as tp
    card = sm.card_json(_report("30m", [f"NIFTY BANK|ST(7,{k})|30m" for k in range(12)]))
    live = sm.card_json(_report("30m", ["LIVE|STAGED_BREAKOUT CE|30m"], live=True))
    daily = sm.card_json(_report("D", ["NIFTY 50|PDH|D"]))
    folder = tmp_path / "2026-11-05-strategy-matrix"
    folder.mkdir()
    (folder / "study.json").write_text(json.dumps({"kind": "strategy_matrix", "ran": "2026-11-05", "title": "t"}))
    for name, c in (("30m", {**card, "rows": card["rows"] + live["rows"]}), ("D", daily)):
        (folder / f"strategy_matrix_card_{name}.json").write_text(json.dumps(c))
    studies = sr.read_all(tmp_path)
    assert studies[0]["kind"] == "strategy_matrix" and studies[0]["variants"] == 14
    assert {x["timeframe"] for x in studies[0]["by_timeframe"]} == {"30m", "D"}
    night = {"session": "2026-11-06", "matrix": {"timeframes": [
        {"timeframe": "D", "state": "DONE", "rows": rl.matrix_rows(sm.card_json(_report("D", ["NIFTY BANK|ST(7,4)|D"])))},
        {"timeframe": "5m", "state": "WAITING_BUDGET"}]}}
    out = tp.summary([night], {}, {}, studies)
    tf = out["by_timeframe"]
    assert tf["label"] == "MODELLED / RESEARCH"
    assert {(x["timeframe"], x["source"]) for x in tf["timeframes"]} == {("30m", "study 2026-11-05"), ("D", "nightly 2026-11-06")}
    rows30 = [r for r in tf["rows"] if r["timeframe"] == "30m"]
    assert len([r for r in rows30 if not r["live_family"]]) == 8
    assert [r["variant"] for r in rows30 if r["live_family"]] == ["LIVE|STAGED_BREAKOUT CE|30m"]
    assert set(rows30[0]) >= {"timeframe", "variant", "status", "selection_r", "oos_r", "label", "source"}
    assert [r["variant"] for r in tf["rows"] if r["timeframe"] == "D"] == ["NIFTY BANK|ST(7,4)|D"]
    assert all("rows" not in s for s in out["studies"])                 # the rows travel once, in by_timeframe


def test_the_performance_read_carries_the_by_timeframe_block_beside_the_paper_matrix(tmp_path):
    from ideas import performance
    from ideas.paper_ledger import PaperLedger
    ledger = PaperLedger(tmp_path / "x-paper-ledger.sqlite3")
    night = {"schema": rl.SCHEMA, "session": "2026-11-05", "built_at": NOW.isoformat(), "matrix": {"timeframes": [
        {"timeframe": "60m", "state": "DONE", "rows": rl.matrix_rows(sm.card_json(_report("60m", ["NIFTY BANK|PDH|60m"])))}]}}
    rl.write_body(ledger, night)
    block = performance._by_timeframe(ledger)
    sixty = [r for r in block["rows"] if r["timeframe"] == "60m"]   # the nightly slice wins over the committed study
    assert block["label"] == "MODELLED / RESEARCH" and [r["variant"] for r in sixty] == ["NIFTY BANK|PDH|60m"]
    assert sixty[0]["source"] == "nightly 2026-11-05"


# ── the forward paper-only candidate (NIFTY BANK Supertrend 7,4 flip on 30m) ─────────────────────────────────────────
def test_the_candidate_is_a_forward_paper_trial_recorded_once_and_never_ready(tmp_path, monkeypatch):
    import yaml
    from backtest.tools import forward_paper_trial as fpt
    from ideas import tuning_progress as tp
    spec = fpt.TRIALS["T-2770"]
    assert spec["kind"] == "matrix" and spec["variants"] == ["NIFTY BANK|ST(7,4)|30m"]
    assert spec["variants"][0] in sm.VARIANTS                        # the pre-registered matrix variant itself
    monkeypatch.setattr(fpt, "TRIALS", {"T-2770": spec})            # this trial alone (the others: own tests)
    calls = []

    def matrix(root, session, s):
        calls.append(session)
        return None if session == "2026-11-05" else {s["variants"][0]: [-120.0, 300.0]}
    got = fpt.nightly("2026-11-04", tmp_path, matrix=matrix, staged=lambda *a: {}, rules=lambda *a: {},
                      record_candidates=lambda *a: 0, extract=lambda *a: None)
    assert got["T-2770"] == "not started" and calls == []             # forward only
    assert fpt.nightly("2026-11-05", tmp_path, matrix=matrix, staged=lambda *a: {}, rules=lambda *a: {},
                       record_candidates=lambda *a: 0, extract=lambda *a: None)["T-2770"] == "waiting for the session's bars"
    for _ in range(2):
        fpt.nightly("2026-11-06", tmp_path, matrix=matrix, staged=lambda *a: {}, rules=lambda *a: {},
                    record_candidates=lambda *a: 0, extract=lambda *a: None)
    rows = trial_ledger.read_rows(tmp_path / "forward_trials" / "ledger.jsonl")
    mine = [r for r in rows if r["trial"] == "T-2770"]
    assert len(mine) == 1 and mine[0]["layer"] == "MODELLED" and "PAPER TRIAL" in mine[0]["label"]   # once
    fc = tp.forward_candidate(rows, spec)
    assert fc["ready_to_take"] is False and "never ready to take" in fc["label"]
    assert (fc["sessions"], fc["trades"], fc["net_total"]) == (1, 2, 180.0)
    # it is no live idea family: nothing on the Desk can make a card of it
    strategies = yaml.safe_load((Path(__file__).resolve().parents[2] / "config" / "strategies.yaml").read_text(encoding="utf-8"))
    assert "SUPERTREND" not in json.dumps(strategies).upper()


def test_the_candidate_session_walks_through_the_matrix_engine_and_exits_by_the_plan():
    from backtest.tools import forward_paper_trial as fpt
    days = [date(2026, 11, 5) + timedelta(days=i) for i in range(3)]
    d = sm.build_data([b for x in days for b in _bars(x)], {x.isoformat() for x in days}, 60)
    p = sm.load_prereg()["params"]

    class Pricer:
        def contract(self, *a):
            return None
    times = {"from": time(9, 20), "until": time(14, 30), "exit_by": time(15, 15), "cut": time(13, 30)}
    assert fpt.matrix_session(d, fpt.TRIALS["T-2770"], "2026-11-20", Pricer(), times, p) is None   # no bars yet
    got = fpt.matrix_session(d, fpt.TRIALS["T-2770"], "2026-11-07", Pricer(), times, p)
    sigs = [s for s in sm.signals(d, sm.Variant("ST", "30m", (7, 4)), p) if d.sess[s.i] == 2
            and times["from"] <= d.close_time(s.i) <= times["until"]]
    assert got is None if sigs else got == []                          # unpriced: recorded later, never as empty

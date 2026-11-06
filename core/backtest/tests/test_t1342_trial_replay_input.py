"""T-1342 / T-1350 / T-2347 (live check 6 Nov 2026): every staged forward trial row read n = 0 from 26 Oct.

Root cause, from the 6 Nov volume copy: staged_replay read underlying bars from history/ and universe/minute/, and no live
volume has either folder; the minute_history job writes minute_history/{minute,day}. The replay saw no symbol, returned
no idea, and the ledger recorded "no trade", which blocked the session from being recorded again. Synthetic files and rows;
no Kite call."""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

from backtest import staged_replay as sr
from backtest.tools import catalogue
from backtest.tools import forward_paper_trial as fpt
from backtest.tools import staged_activation_study as sas
from backtest.tools.scoreboard import label_trades, load_configs
from ideas.ideas.series import IST, Bar

SESSION = "2026-11-05"


def _write(path: Path, candles: list) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"candles": candles}), encoding="utf-8")


def _live_layout(root: Path, session: str = SESSION) -> Path:
    """The folders a live replay volume holds (no history/, no universe/minute/)."""
    minute = [[f"{session}T09:15:00+0530", 100, 101, 99, 100.5, 10]]
    day = [["2026-11-04T00:00:00+0530", 100, 101, 99, 100.5, 10]]
    _write(root / "minute_history" / "minute" / "NIFTY_50.json", minute)
    _write(root / "minute_history" / "minute" / "ABB.json", minute)
    _write(root / "minute_history" / "minute" / "NOTFNO.json", minute)
    _write(root / "minute_history" / "day" / "NIFTY_50.json", day)
    _write(root / "universe" / "day" / "ABB.json", day)
    return root


@pytest.fixture
def underlyings(monkeypatch):
    monkeypatch.setattr(catalogue, "option_underlyings", lambda **_k: {"ABB"})


def test_the_replay_reads_the_folders_the_live_volume_has(tmp_path, underlyings):
    got = sas.replay_input(_live_layout(tmp_path), date(2026, 11, 5))
    assert got == {"symbols": 1, "session_bars": True}        # old code: no folder, so no symbol and no bar
    assert len(sr.underlying_minutes("NIFTY 50")) == 1 and len(sr.underlying_daily("NIFTY 50")) == 1
    assert len(sr.underlying_minutes("ABB")) == 1 and len(sr.underlying_daily("ABB")) == 1


def test_a_session_the_bars_do_not_hold_is_not_ready(tmp_path, underlyings):
    assert sas.replay_input(_live_layout(tmp_path), date(2026, 11, 6))["session_bars"] is False


def test_a_stock_added_to_fno_after_the_session_is_left_out_of_that_replay(tmp_path, monkeypatch):
    """26 Oct: COROMANDEL had no catalogue snapshot by that open, and the replay of the whole session stopped on it."""
    monkeypatch.setattr(catalogue, "option_underlyings",
                        lambda *, as_of: {"ABB"} if as_of.date() >= date(2026, 11, 5) else set())
    _live_layout(tmp_path)
    assert sas.replay_input(tmp_path, date(2026, 11, 5))["symbols"] == 1
    assert sas.replay_input(tmp_path, date(2026, 10, 26))["symbols"] == 0


def test_a_replayed_trade_has_a_net_after_costs(tmp_path):
    """T-3132 made an unmeasured side UNAVAILABLE: with no symbol every label's net was None, and the trial dropped it."""
    start = datetime(2026, 11, 5, 10, 0, tzinfo=IST)
    bars = [Bar(start + timedelta(minutes=i), 100.0, 106.0, 99.0, 105.0, 100.0) for i in range(5)]

    class Premium:
        def get(self, _name):
            return bars, bars, "1minute"
    trade = {"entered": True, "tradingsymbol": "ABB26NOV5000CE", "lot_size": 125, "entry": 100.0, "stop": 90.0,
             "targets": [105.0], "entry_at": start}
    label_trades([trade], Premium(), load_configs())
    assert trade["outcome"] == "T1_BEFORE_STOP" and trade["label"]["net_rupees"] is not None


def _nothing_else(monkeypatch, trials: tuple[str, ...]) -> None:
    monkeypatch.setattr(fpt, "TRIALS", {k: v for k, v in fpt.TRIALS.items() if k in trials})


def _rules(root, session, variants, memo):
    return {v: [{"id": "a", "session": session, "symbol": "ABB", "family": "STAGED_BREAKDOWN", "entered": True,
                 "outcome": "STOP_FIRST", "entry_at": f"{session}T10:00:00+05:30", "net": -100.0}] for v in variants}


def test_no_input_records_no_row_and_the_job_fails(tmp_path, monkeypatch, underlyings):
    _nothing_else(monkeypatch, ("T-1342", "T-1350"))
    tmp_path.joinpath("minute_history").mkdir()
    got = fpt.nightly(SESSION, tmp_path, staged=lambda *a: {"CURRENT": []}, rules=_rules)
    assert got == {"T-1342": fpt.STAGED_NO_INPUT, "T-1350": fpt.STAGED_NO_INPUT}
    assert not (tmp_path / "forward_trials" / "ledger.jsonl").exists()      # old code: an n = 0 row per variant
    assert fpt.main(["nightly", "--session", SESSION, "--data-dir", str(tmp_path)]) == 2


def test_a_real_day_without_a_trade_says_what_was_replayed(tmp_path, monkeypatch, underlyings):
    _nothing_else(monkeypatch, ("T-1342",))
    _live_layout(tmp_path)
    variants = fpt.TRIALS["T-1342"]["variants"]
    assert fpt.nightly(SESSION, tmp_path, staged=lambda *a: {v: [] for v in variants})["T-1342"] == 3
    rows = [json.loads(x) for x in (tmp_path / "forward_trials" / "ledger.jsonl").read_text().splitlines()]
    assert rows[0]["n"] == 0 and rows[0]["replay"] == {"symbols": 1, "session_bars": True}
    assert not fpt.void_row(rows[0])


def _old_empty_row(ledger: Path, trial: str, session: str, variants: list[str]) -> None:
    ledger.parent.mkdir(parents=True, exist_ok=True)
    with ledger.open("a", encoding="utf-8") as handle:
        for v in variants:
            handle.write(json.dumps({"trial": trial, "session": session, "layer": "STAGED_REPLAY", "variant": v, "n": 0,
                                     "net_total": 0, "nets": [], "label": fpt.LABEL}) + "\n")


def test_old_empty_rows_are_void_and_a_recompute_records_the_session_labelled(tmp_path, monkeypatch, underlyings):
    _nothing_else(monkeypatch, ("T-1350", "T-1839"))
    _live_layout(tmp_path)
    ledger = tmp_path / "forward_trials" / "ledger.jsonl"
    variants = fpt.TRIALS["T-1350"]["variants"]
    _old_empty_row(ledger, "T-1350", SESSION, variants)
    assert fpt.report(ledger)["trials"]["T-1350"]["sessions_recorded"] == 0
    assert fpt.report(ledger)["trials"]["T-1350"]["sessions_void"] == 1

    got = fpt.nightly(SESSION, tmp_path, rules=_rules, recomputed=True)
    assert got == {"T-1350": 2}                                             # old code: 0, the empty row held the key
    block = fpt.report(ledger)["trials"]["T-1350"]
    assert (block["sessions_recorded"], block["sessions_recomputed"], block["sessions_void"]) == (1, 1, 0)
    assert block["layers"]["STAGED_REPLAY"]["LIVE_RULE"]["trades"] == 1
    daily = json.loads((tmp_path / "forward_trials" / SESSION / "daily_T-1350.json").read_text())
    assert daily["recomputed"] is True and daily["ideas_compared"] == 1
    assert fpt.nightly(SESSION, tmp_path, rules=_rules, recomputed=True) == {"T-1350": 0}   # once


def test_old_empty_rows_do_not_use_up_the_ten_sessions(tmp_path, monkeypatch):
    monkeypatch.setitem(fpt.TRIALS["T-1350"], "sessions", 1)
    ledger = tmp_path / "ledger.jsonl"
    _old_empty_row(ledger, "T-1350", "2026-11-02", fpt.TRIALS["T-1350"]["variants"])
    assert fpt.complete(ledger, "T-1350", SESSION) is False                 # old code: "complete"

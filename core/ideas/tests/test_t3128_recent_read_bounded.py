"""T-3128: the backtest's trades.jsonl grows with 10 years of Kite bars (58,410 rows / 83 MB on 8 Nov 2026, the loss-filter
file 351 MB); the ideas service (4 GB) reads both for the Backtest page's recent windows (backtest_summary
.read_recent_inputs). Measured on a copy of the live files: the read held 398 MB (every window loss-filter row kept
whole, its ~4 KB ``inputs`` included, until the counterfactuals were cut out); now each row is cut as it is read and a
row of a layer no report uses is not held: 177 MB, the same report, and the same on a 10-year synthetic file (635 MB).

And: a type could read Proven on survivor trades (a monthly F&O list, the stored-daily universe or today's list: stocks
that left since are never replayed) with no label on the stage; every stage on a recent-only figure now states it.
SIMULATED rows on a fixed calendar; no clock, no Kite, no orders."""
from __future__ import annotations

import json
import tracemalloc
from datetime import date, timedelta
from pathlib import Path

from ideas import backtest_summary as bs
from ideas.ideas import type_lifecycle as L
from ideas.tests.proof_fixtures import RULE, with_days

INPUTS = {"bars": [[i, 100.0 + i, 101.0 + i, 99.0 + i, 100.5 + i] for i in range(600)]}   # ~25 KB, like `inputs`


def _sessions(n: int) -> list[str]:
    day, out = date(2016, 1, 4), []
    while len(out) < n:
        if day.weekday() < 5:
            out.append(day.isoformat())
        day += timedelta(days=1)
    return out


def _trade(session: str, layer: str = "MODELLED", interval: str = "5minute") -> dict:
    return {"family": "STAGED_BREAKOUT", "side": "CE", "layer": layer, "interval": interval, "session": session,
            "entry_at": f"{session}T10:00:00+05:30", "symbol": "NIFTY", "outcome": "T1_BEFORE_STOP", "net_rupees": 50.0,
            "regime": "TREND_UP"}


def _files(tmp_path: Path, old_sessions: int, per_session: int = 3) -> tuple[Path, Path, list[str]]:
    days = _sessions(old_sessions + 60)
    trades, rejected = tmp_path / "trades.jsonl", tmp_path / "rejected_candidates.jsonl"
    with open(trades, "w", encoding="utf-8") as out:
        for d in days:
            for _ in range(per_session):
                out.write(json.dumps(_trade(d), separators=(",", ":")) + "\n")
            out.write(json.dumps(_trade(d, layer="SCREEN", interval="day"), separators=(",", ":")) + "\n")
    with open(rejected, "w", encoding="utf-8") as out:
        for d in days:
            for _ in range(per_session):
                row = {"record_type": "rejected_candidate", "reason_code": "LOSS_FILTER", "session": d, "inputs": INPUTS,
                       "counterfactual": {**_trade(d), "outcome": "STOP_FIRST", "net_rupees": -300.0,
                                          "loss_filters_failed": "cost_share"}}
                out.write(json.dumps(row, separators=(",", ":")) + "\n")
    return trades, rejected, days


def test_the_rows_held_do_not_grow_with_the_years_of_history(tmp_path):
    short, long = tmp_path / "short", tmp_path / "long"
    short.mkdir(), long.mkdir()
    a = bs.read_recent_inputs(*_files(short, 20)[:2], None)
    b = bs.read_recent_inputs(*_files(long, 2_000)[:2], None)
    assert len(a[0]) == len(b[0]) == 60 * 3 and len(a[1]) == len(b[1]) == 60 * 3   # the 60-session window only
    assert len(b[2]) == 2_060                                                         # every tested session is known


def test_a_row_of_a_layer_no_report_uses_is_not_held(tmp_path):
    trades, _, _ = bs.read_recent_inputs(*_files(tmp_path, 5)[:2], None)
    assert {(t["layer"], t["interval"]) for t in trades} == {("MODELLED", "5minute")}   # old code held SCREEN|day too


def test_the_loss_filter_rows_are_cut_to_their_counterfactual_as_they_are_read(tmp_path):
    trades_path, rejected_path, _ = _files(tmp_path, 5, per_session=20)   # 1,200 window rows of ~25 KB = ~30 MB of text
    tracemalloc.start()
    try:
        _, cf, _ = bs.read_recent_inputs(trades_path, rejected_path, None)
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert len(cf) == 1_200 and all("inputs" not in c for c in cf)
    assert peak < 12 * 2 ** 20, f"peak {peak / 2 ** 20:.1f} MB"   # old code held every decoded row: well over 100 MB


def test_the_report_is_the_same_rows_as_before(tmp_path):
    trades, cf, sessions = bs.read_recent_inputs(*_files(tmp_path, 30)[:2], None)
    out = bs.recent_report(trades, cf, sessions, None, {}, {"min_trades": 30, "min_sessions": 20}, ("MODELLED|5minute",))
    fam = out["families"]["STAGED_BREAKOUT|CE"]
    assert out["state"] == "OK" and fam["last_60"]["trades"] == 180 and fam["loss_filter"]["filtered_trades"] == 180


STAGED = ("STAGED_BREAKOUT", "BUY", "OPTION")


def _recent_row(basis: dict) -> dict:
    return {"family": "STAGED_BREAKOUT", "side": "CE", "basis": L.RECENT_ONLY, "trades": 400, "sessions": 60,
            "enough": True, "minimum": {"min_trades": 200, "min_sessions": 40}, "expectancy_rs": 50.0,
            "certification": "NOT_CERTIFIED", "approval": None, "evidence_basis": basis}


def test_a_proven_type_on_survivor_trades_states_the_label():
    records = {STAGED: with_days({"n": 30, "mean_net_rupees": 45.0, "mean_net_r": 0.05})}
    out = L.stage(STAGED, [_recent_row({L.FO_LIST_MONTHLY: 300, "NFO_CATALOGUE_SNAPSHOT": 100})], records, RULE)
    assert out["state"] == L.PROVEN
    assert out["survivor_trades"] == 300
    assert "recent sessions only" in out["text"] and "300 of 400 trades are survivor trades" in out["text"]
    assert "stocks since dropped from F&O unseen" in out["text"]


def test_a_watch_stage_and_todays_list_carry_the_label_too():
    records = {STAGED: with_days({"n": 30, "mean_net_rupees": 45.0, "mean_net_r": 0.05})}
    losing = {**_recent_row({L.CURRENT_LIST_SURVIVORSHIP: 400}), "expectancy_rs": -50.0}   # the backtest does not support it
    out = L.stage(STAGED, [losing], records, RULE)
    assert out["state"] == L.WATCH and out["survivor_trades"] == 400
    assert "400 on today's F&O list" in out["text"] and "400 of 400 trades are survivor trades" in out["text"]


def test_a_long_run_or_point_in_time_figure_has_no_survivor_label():
    records = {STAGED: with_days({"n": 30, "mean_net_rupees": 45.0, "mean_net_r": 0.05})}
    long_run = {"family": "STAGED_BREAKOUT", "side": "CE", "trades": 120, "certification": "NOT_CERTIFIED",
                "approval": None, "expectancy_rs": 50.0}
    out = L.stage(STAGED, [long_run], records, RULE)
    assert (out["state"], out["survivor_trades"]) == (L.PROVEN, 0) and "survivor" not in out["text"]
    snap = L.stage(STAGED, [_recent_row({"NFO_CATALOGUE_SNAPSHOT": 400})], records, RULE)
    assert snap["survivor_trades"] == 0 and snap["text"].endswith("(recent sessions only)")

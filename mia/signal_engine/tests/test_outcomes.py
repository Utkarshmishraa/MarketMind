import json
from datetime import date, datetime, timedelta

import pytest

from signal_engine import outcomes
from signal_engine.bars import IST
from signal_engine.state import StateStore
from signal_engine.store import ParquetStore
from signal_engine.types import Bar, Signal

DAY = date(2026, 10, 6)
ENTRY_AT = datetime(2026, 10, 6, 10, 0, tzinfo=IST)
EXIT_AT = datetime(2026, 10, 6, 14, 30, tzinfo=IST)


def mk(minute_offset, o, h, l, c, start=ENTRY_AT):
    return Bar("NIFTY 50", "1m", start + timedelta(minutes=minute_offset), o, h, l, c, 10, "TICKS", 3)


def flat(n, price=100.0, start=ENTRY_AT, first=0):
    return [mk(first + i, price, price + 0.1, price - 0.1, price, start) for i in range(n)]


def long_ev(bars, exit_at=EXIT_AT):
    return outcomes.evaluate("CE", 100.0, 99.0, ENTRY_AT, bars, exit_at)       # risk 1.0


def test_long_hits_1r_then_1_5r_then_runs_to_time_exit():
    bars = [mk(0, 100, 100.5, 99.8, 100.4), mk(3, 100.4, 101.0, 100.3, 100.9), mk(5, 100.9, 101.6, 100.8, 101.5)]
    bars += flat(270 - 6, 101.2, first=6)       # to 14:29
    r = long_ev(bars)
    assert r["status"] == "COMPLETE" and r["first_event"] == "R1" and r["minutes_to_first"] == 3
    assert (r["hit_1r"], r["hit_1_5r"]) == (1, 1) and r["r15_minutes"] == 5
    assert r["r_at_1r"] == 1.0 and r["r_at_1_5r"] == 1.5
    assert r["mfe_r"] == 1.6 and r["mae_r"] == 0.2


def test_stop_first_and_tie_rule_same_bar():
    r = long_ev([mk(0, 100, 100.2, 99.9, 100.1), mk(1, 100.1, 102.0, 98.9, 101)])   # bar 1 touches 1.5R and the stop
    assert r["first_event"] == "STOP" and r["stop_minutes"] == 1 and r["hit_1r"] == 0 and r["hit_1_5r"] == 0
    assert r["r_at_1r"] == -1.0 and r["r_at_1_5r"] == -1.0
    assert r["mfe_r"] == 0.2          # the ambiguous stop bar's favourable side is not counted
    assert r["mae_r"] == 1.1 and r["status"] == "COMPLETE"


def test_short_pe_is_direction_aware():
    bars = [mk(0, 100, 100.3, 99.5, 99.6), mk(2, 99.6, 99.7, 98.4, 98.6)] + flat(10, 98.8, first=3)
    r = outcomes.evaluate("PE", 100.0, 101.0, ENTRY_AT, bars, ENTRY_AT + timedelta(minutes=13))
    assert r["first_event"] == "R1" and r["r1_minutes"] == 2 and r["hit_1_5r"] == 1 and r["status"] == "COMPLETE"
    assert r["mae_r"] == 0.3 and r["mfe_r"] == 1.6
    stopped = outcomes.evaluate("PE", 100.0, 101.0, ENTRY_AT, [mk(0, 100, 101.2, 99.9, 101)], EXIT_AT)
    assert stopped["first_event"] == "STOP" and stopped["r_at_1r"] == -1.0


def test_time_exit_uses_last_close_in_r():
    bars = flat(269, 100.0)                    # 10:00..14:28
    bars.append(mk(269, 100.0, 100.4, 99.9, 100.5))      # 14:29 close 100.5 -> +0.5R
    r = long_ev(bars)
    assert r["status"] == "COMPLETE" and r["first_event"] == "TIME" and r["minutes_to_first"] == 270
    assert r["r_at_1r"] == 0.5 and r["r_at_1_5r"] == 0.5 and r["hit_1r"] == 0


def test_open_when_bars_end_early_and_no_data_and_invalid_risk():
    assert long_ev(flat(30))["status"] == "OPEN"
    assert long_ev([])["status"] == "NO_DATA"
    assert long_ev([mk(-5, 100, 100, 100, 100, ENTRY_AT)])["status"] == "NO_DATA"     # before the signal only
    bad = outcomes.evaluate("CE", 100.0, 100.5, ENTRY_AT, flat(5), EXIT_AT)
    assert bad["status"] == "INVALID_RISK" and bad["r_at_1r"] is None
    assert outcomes.evaluate("CE", 100.0, 100.0, ENTRY_AT, flat(5), EXIT_AT)["status"] == "INVALID_RISK"


def _setup(tmp_path, delivery="OBSERVED", side="CE", bars=None):
    pytest.importorskip("pyarrow")
    root = tmp_path / "root"
    st = StateStore(root / "state" / "engine.sqlite3")
    trig = Bar("NIFTY 50", "5m", ENTRY_AT - timedelta(minutes=5), 100, 100, 100, 100, 1, "TICKS")
    sig = Signal("sig1", "NIFTY 50", 256265, side, "2026-10-06", trig, 100.0, 99.0, 100.0, (), "hash")
    st.save_signal(sig, delivery)
    st.save_signal(Signal("sig2", "NIFTY 50", 256265, "CE", "2026-10-06", trig, 100.0, 99.0, 100.0, (), "hash"), "BLOCKED")
    st.close()
    ParquetStore(root).write_bars("NIFTY 50", DAY, bars if bars is not None else flat(270, 100.3))
    return root


def test_run_records_only_observed_is_idempotent_and_keeps_final(tmp_path):
    root = _setup(tmp_path)
    db = root / "state" / "engine.sqlite3"
    res = outcomes.run("2026-10-06", db, root, exit_at_hhmm="14:30")
    assert res["signals"] == 1 and res["written"] == 1 and res["by_status"] == {"COMPLETE": 1}
    again = outcomes.run(None, db, root)                                  # default = last session
    assert again["session"] == "2026-10-06" and again["kept_final"] == 1 and again["written"] == 0
    conn = outcomes.connect_db(db)
    rows = conn.execute("SELECT * FROM signal_outcomes").fetchall()
    assert len(rows) == 1 and rows[0]["signal_id"] == "sig1" and rows[0]["first_event"] == "TIME"
    assert conn.execute("PRAGMA busy_timeout").fetchone()[0] == 30000
    outcomes.migrate(conn)                                                # idempotent migration
    assert conn.execute("SELECT COUNT(*) FROM signal_outcomes").fetchone()[0] == 1
    conn.close()


def test_open_row_is_reevaluated_when_more_bars_arrive(tmp_path):
    root = _setup(tmp_path, bars=flat(20, 100.2))
    db = root / "state" / "engine.sqlite3"
    assert outcomes.run("2026-10-06", db, root)["by_status"] == {"OPEN": 1}
    ParquetStore(root).write_bars("NIFTY 50", DAY, flat(270, 100.2))
    assert outcomes.run("2026-10-06", db, root)["by_status"] == {"COMPLETE": 1}
    conn = outcomes.connect_db(db)
    assert conn.execute("SELECT COUNT(*) FROM signal_outcomes").fetchone()[0] == 1
    conn.close()


def test_cli_missing_db_and_no_observed(tmp_path, capsys):
    pytest.importorskip("pyarrow")
    assert outcomes.main(["--db", str(tmp_path / "none.sqlite3"), "--data-root", str(tmp_path)]) == 0
    assert "no engine database" in capsys.readouterr().out
    root = _setup(tmp_path, delivery="BLOCKED")
    assert outcomes.main(["--data-root", str(root)]) == 0
    assert json.loads(capsys.readouterr().out)["note"] == "no observed signals"
    with pytest.raises(ValueError):
        outcomes.main(["--date", "yesterday", "--data-root", str(root)])


def test_no_order_calls_in_module():
    src = open(outcomes.__file__, encoding="utf-8").read()
    for word in ("place_order", "modify_order", "cancel_order"):
        assert word not in src


def _report_module():
    import importlib.util
    from pathlib import Path
    path = Path(__file__).resolve().parents[3] / "scripts" / "session_report.py"
    spec = importlib.util.spec_from_file_location("session_report_t300", path)
    mod = importlib.util.module_from_spec(spec)
    import sys
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def test_wilson_interval_known_values():
    rep = _report_module()
    assert rep.wilson(0, 0) is None
    lo, hi = rep.wilson(5, 10)
    assert (lo, hi) == (0.237, 0.763)
    assert rep.wilson(0, 5)[0] == 0.0 and rep.wilson(5, 5)[1] == 1.0


def test_report_section_counts_rates_only_and_private(tmp_path, monkeypatch):
    root = _setup(tmp_path)
    db = root / "state" / "engine.sqlite3"
    outcomes.run("2026-10-06", db, root)
    rep = _report_module()
    study = tmp_path / "study"
    study.mkdir()
    monkeypatch.setenv("SESSION_ENGINE_DB", str(db))
    sec = rep.engine_outcomes_section(study, "2026-10-06", False)
    assert sec["available"] and "UNPROVEN" in sec["label"]
    assert sec["day"]["signals"] == 1 and sec["day"]["outcomes"] == 1
    assert sec["day"]["hit_1r"]["break_even_rate"] == 0.5 and sec["day"]["hit_1_5r"]["break_even_rate"] == 0.4
    rep.assert_private({"engine_outcomes": sec})
    assert "NIFTY" not in json.dumps(sec)
    monkeypatch.delenv("SESSION_ENGINE_DB")
    assert rep.engine_outcomes_section(study, "2026-10-06", False)["available"] is False

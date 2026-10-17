"""T-829 paper ledger: one PAPER row per entered idea of a session, fills labelled, idempotent and resumable.
SIMULATED fixtures only (no Kite, no orders). Before T-829 no ledger existed (orchestrator.paper_ledger missing)."""
from __future__ import annotations

import json
from datetime import timedelta
from pathlib import Path

import pytest

from orchestrator import paper_ledger as pl
from orchestrator.tests.test_t236_session_outcomes import ACT, DAY, STOP, T1, WATCH, at, make, store
from replay_lab.outcomes import load_costs

MIA = Path(__file__).resolve().parents[2]
SYMBOL = "X26OCT105CE"


def tape(tmp_path, quotes) -> Path:
    """A recorded option-quote tape (quote_tape format) for DAY: [(HH:MM:SS, ask, bid)]."""
    root = tmp_path / "tapes"
    folder = root / DAY.isoformat()
    folder.mkdir(parents=True)
    lines = []
    for hms, ask, bid in quotes:
        h, m, s = (int(x) for x in hms.split(":"))
        moment = at(f"{h:02d}:{m:02d}") + timedelta(seconds=s)
        lines.append(json.dumps({"r": moment.isoformat(), "q": {"tradingsymbol": SYMBOL, "source": "KITE",
                                                                "leg": {"askPrice": ask, "bidprice": bid}}}))
    (folder / "option_quotes.ndjson").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return root


def session(tmp_path):
    s = store(tmp_path)
    s.save_ideas([make("WIN", [ACT, T1], "ACTIVE"), make("LOSS", [ACT, STOP], "CLOSED", family="OTHER_FAM"),
                  make("EXP", [ACT, ("TIME_EXIT", "15:15", 5.0, dict(return_pct=-2.0))], "CLOSED"),
                  make("NOENT", [WATCH], "PENDING")])
    return s


def rows_of(ledger):
    with ledger.connect() as conn:
        return {r["idea_id"]: dict(r) for r in conn.execute("SELECT * FROM paper_ledger")}


def test_t829_one_paper_row_per_entered_idea_with_labelled_fills(tmp_path):
    s = session(tmp_path)
    ledger = pl.PaperLedger(tmp_path / "ledger.sqlite3")
    pl.run(s, ledger, DAY, load_costs(), tape_roots=[])           # no tape: every fill is labelled FALLBACK / CANDLE
    rows = rows_of(ledger)
    assert set(rows) == {"WIN", "LOSS", "EXP"}                   # NOENT never entered: no paper row
    assert all(r["basis"] == "PAPER" and r["provenance"] == "LIVE" and r["session"] == DAY.isoformat()
               for r in rows.values())
    loss = rows["LOSS"]
    assert loss["family"] == "OTHER_FAM" and loss["gate_verdict"] == "HOLD" and loss["rule_version"]
    assert loss["entry_fill"] == 5.1 and loss["entry_fill_basis"] == "FALLBACK"
    assert loss["exit_fill"] == 4.2 and loss["exit_fill_basis"] == "CANDLE" and loss["status"] == "CLOSED"
    assert loss["gross_r"] == -1.0 and loss["costs_rupees_1_lot"] > 0 and loss["net_r"] < -1.0
    assert loss["cost_basis"] == "costs.yaml fallback slippage"
    assert rows["WIN"]["outcome"] == "T1_BEFORE_STOP" and rows["WIN"]["status"] == "OPEN"   # stop at cost, still open
    assert rows["WIN"]["net_r"] is None and rows["WIN"]["exit_fill"] is None
    assert rows["EXP"]["outcome"] == "EXPIRED" and rows["EXP"]["exit_fill"] == 5.0


def test_t829_recorded_quotes_are_used_before_candles(tmp_path):
    s = session(tmp_path)
    ledger = pl.PaperLedger(tmp_path / "ledger.sqlite3")
    root = tape(tmp_path, [("10:20:05", 5.2, 5.0), ("10:40:10", 4.1, 4.0)])
    pl.run(s, ledger, DAY, load_costs(), tape_roots=[str(root)])
    loss = rows_of(ledger)["LOSS"]
    assert loss["entry_fill"] == 5.2 and loss["entry_fill_basis"] == "TAPE"     # the recorded ask, not the trigger
    assert loss["exit_fill"] == 4.0 and loss["exit_fill_basis"] == "TAPE"       # the recorded bid at the stop bar
    assert loss["gross_r"] == round((4.0 - 5.2) / 0.9, 4)
    assert loss["cost_basis"] == "costs.yaml quoted entry"


def test_t829_alert_quote_is_the_first_choice():
    row = {"idea_id": "A", "side": "BUY", "entry": 5.1, "tradingsymbol": SYMBOL, "entry_at": at("10:20").isoformat(),
           "journal": {"at_alert": {"ask": 5.3, "bid": 5.0, "quote_as_of": "2026-10-06T10:20:30+05:30"}}}
    assert pl.entry_fill(row, None) == (5.3, "ALERT_QUOTE", "2026-10-06T10:20:30+05:30")
    row["journal"] = {"at_alert": {"ask": None, "bid": None}}
    assert pl.entry_fill(row, None) == (5.1, "FALLBACK", None)


def test_t829_rerun_is_idempotent(tmp_path):
    s = session(tmp_path)
    ledger = pl.PaperLedger(tmp_path / "ledger.sqlite3")
    first = pl.run(s, ledger, DAY, load_costs(), tape_roots=[])
    before = rows_of(ledger)
    second = pl.run(s, ledger, DAY, load_costs(), tape_roots=[])
    assert rows_of(ledger) == before and len(before) == 3
    assert first[-1]["fingerprint"] == second[-1]["fingerprint"]
    with ledger.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM paper_ledger_runs").fetchone()[0] == 1


def test_t829_a_later_run_re_settles_earlier_open_rows(tmp_path):
    s = session(tmp_path)
    ledger = pl.PaperLedger(tmp_path / "ledger.sqlite3")
    pl.run(s, ledger, DAY, load_costs(), tape_roots=[])
    written = pl.run(s, ledger, DAY + timedelta(days=1), load_costs(), tape_roots=[])
    assert [w["session"] for w in written] == [DAY.isoformat(), (DAY + timedelta(days=1)).isoformat()]
    assert pl.run(s, ledger, DAY + timedelta(days=1), load_costs(), tape_roots=[], refresh_open=False)[0]["session"] \
        == (DAY + timedelta(days=1)).isoformat()


def test_t829_missing_idea_database_is_a_config_error(tmp_path, capsys):
    assert pl.main(["--session", DAY.isoformat(), "--db", str(tmp_path / "absent.sqlite3")]) == pl.EXIT_CONFIG_ERROR
    assert "idea database not found" in capsys.readouterr().err


def test_t829_cli_writes_the_ledger_next_to_the_trading_database(tmp_path, monkeypatch):
    s = session(tmp_path)
    result = tmp_path / "result.json"
    monkeypatch.setenv("BATCH_RESULT_FILE", str(result))
    monkeypatch.delenv("ORCH_QUOTE_TAPE_DIR", raising=False)
    monkeypatch.delenv("INSIGHT_QUOTE_TAPE_DIR", raising=False)
    assert pl.main(["--session", DAY.isoformat(), "--db", str(s.database_path)]) == 0
    assert pl.ledger_path(s.database_path).name == "i-paper-ledger.sqlite3" and pl.ledger_path(s.database_path).is_file()
    body = json.loads(result.read_text(encoding="utf-8"))
    assert body["produced"] == body["expected"] == 3


def test_t829_nightly_job_is_registered_after_the_scoreboard():
    from batch_scheduler.jobs import load_settings
    jobs = load_settings(MIA / "config" / "batches.yaml").jobs
    names = [j.name for j in jobs]
    job = {j.name: j for j in jobs}["paper_ledger"]
    assert names.index("scoreboard") < names.index("paper_ledger")
    assert job.module == "orchestrator.paper_ledger" and tuple(job.args) == ("--session", "{session}")
    assert job.trading_days_only and job.catch_up == "each" and not job.kite_heavy
    assert job.require_output and job.config_error_exit_codes == (pl.EXIT_CONFIG_ERROR,)


def test_t829_no_order_call_in_the_ledger_code():
    for name in ("paper_ledger.py", "paper_scores.py", "paper_ledger_router.py"):
        text = (MIA / "orchestrator" / name).read_text(encoding="utf-8")
        assert not any(word in text for word in ("place_order", "modify_order", "cancel_order")), name


@pytest.mark.parametrize("side", ["SELL"])
def test_t829_costs_are_not_modelled_for_a_short(side):
    row = {"idea_id": "S", "side": side, "entry": 5.0, "stop": 6.0, "targets": [4.0], "levels_valid": True,
           "outcome": "STOP_FIRST", "exit_type": "STOP_HIT", "exit_price": 6.0, "kind": "OPTION", "lot_size": 100,
           "provenance": "LIVE", "gates": {}, "rule_version": "v@1"}
    out = pl.paper_row(row, DAY.isoformat(), load_costs(), None)
    assert out["gross_r"] == -1.0 and out["net_r"] is None and out["cost_basis"] == "NOT_MODELLED"

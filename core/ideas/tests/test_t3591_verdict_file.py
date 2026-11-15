"""T-3591 (T-3377 follow-up): the ideas process stops running backtest code in-process.

The live backtest verdict is evaluated nightly by the jobs step backtest_verdicts (backtest.core.live_verdict) and
written as the verdict file of shared.contracts.backtest_verdict; the ideas service only reads it, through one
fail-closed reader (missing / stale / other-settings / half-written file -> a labelled "Backtest not available",
never a pass, never a block: D-013). The holding modes enforce / enforce_negative and allow_override are deleted.

Old code: ideas/ideas/backtest_gate.py imported backtest at module level and evaluated every verdict in the save path
(verdicts_for read gate.sqlite3 and the backtest's Kite cache), had no file reader, and still accepted the holding
modes. SIMULATED cells and bars, a temporary data root; no Kite, no network, no orders."""
from __future__ import annotations

import copy
import json
import subprocess
import sys
from datetime import date, datetime, timezone
from pathlib import Path

import pytest

from backtest.core import live_verdict
from ideas.ideas import backtest_gate, desk_action
from shared.contracts import risk_rules
from ideas.tests.test_backtest_gate import (BT, CONFIG, DECISION, EVENT, GATE, KEY, LAYER, PROMOTING_RISK, bundle,  # noqa: F401
                                            daily, gate_root, idea, live_store, published_families, regime, subject)
from ideas.tests.verdict_file import publish
from shared.contracts import backtest_verdict as bv

CORE = Path(__file__).resolve().parents[2]
NOW = datetime(2026, 9, 30, 14, 0, tzinfo=timezone.utc)


def file_with(root: Path, verdict: dict, session: str = DECISION.isoformat(), gate: dict | None = None) -> dict:
    name = bv.file_name("OPTION", "INTRADAY_BREAKDOWN", "PE")
    record = bv.manifest(session, gate or PROMOTING_RISK["backtest_gate"], NOW.isoformat(), "v1", "managed exit", {})
    return live_verdict.save(root, {name: {"X": verdict}}, record)


def read(root: Path, event_at: str = "2026-10-01T10:50:00+05:30", gate: dict | None = None) -> dict:
    event = {**EVENT, "at": event_at}
    gate = gate or PROMOTING_RISK["backtest_gate"]
    return backtest_gate.read_verdict(subject(), event, gate, backtest_gate.read_manifest(root), root)


def test_the_ideas_reader_runs_no_backtest_code():
    # a fresh interpreter: importing the reader and reading a verdict loads no backtest module
    code = ("import sys\nfrom ideas.ideas import backtest_gate as g\n"
            "g.verdicts_for(None, [])\ng.read_manifest(None)\n"
            "print(sorted(m for m in sys.modules if m == 'backtest' or m.startswith('backtest.')))")
    out = subprocess.run([sys.executable, "-c", code], cwd=CORE, capture_output=True, text=True, check=True)
    assert out.stdout.strip() == "[]", out.stdout + out.stderr


def test_the_night_writes_and_the_day_reads_the_same_verdict(tmp_path, gate_root):
    store = live_store(tmp_path / "live.sqlite3")
    record = publish(DECISION, store=store, bars={"INDIA VIX": gate_root["vix"]})
    assert record["session"] == DECISION.isoformat() and record["config_version"] == gate_root["version"]
    created = store.save_ideas([idea()])
    stored = created[0]["payload"]["backtest_gate"]
    assert created[0]["status"] == "PENDING_APPROVAL"
    assert stored["verdict"] == "ELIGIBLE", stored["reasons"]
    assert stored["event_id"] == created[0]["event_id"] and stored["event_type"] == "NEW_IDEA"
    assert stored["regime"]["regime_key"] == KEY and stored["n"] == 220 and stored["layer"] == LAYER
    assert stored["regime"]["basis"] == "PREVIOUS_CLOSE"     # the intraday label is stamped at read time
    assert stored["evaluated_at"] == record["written_at"]


@pytest.mark.parametrize("change, code", [
    ("none", "NO_VERDICT_FILE"),
    ("stale", "VERDICT_STALE"),
    ("settings", "VERDICT_VERSION_MISMATCH"),
    ("tampered", "VERDICT_FILE_UNREADABLE"),
])
def test_a_missing_stale_foreign_or_half_written_file_is_not_available_never_a_pass(tmp_path, change, code):
    eligible = live_verdict.evaluate(subject(), EVENT, regime(), bundle(), CONFIG)
    assert eligible["verdict"] == "ELIGIBLE"
    root = tmp_path / "data"
    if change != "none":
        gate = {**PROMOTING_RISK["backtest_gate"], "min_trades": 1} if change == "settings" else None
        file_with(root, eligible, "2026-09-30" if change == "stale" else DECISION.isoformat(), gate)
    if change == "tampered":
        path = bv.folder(root) / bv.file_name("OPTION", "INTRADAY_BREAKDOWN", "PE")
        path.write_text(json.dumps({"X": {**eligible, "expectancy": 9999.0}}), encoding="utf-8")
    try:
        got = read(root)
    except backtest_gate.VerdictFileError:   # verdicts_for turns this into VERDICT_FILE_UNREADABLE
        assert change == "tampered"
        return
    assert got["verdict"] == "HOLD" and got["code"] == code and got["evidence_state"] == bv.DATA_FAULT
    assert backtest_gate.unavailable_text(got).startswith("Backtest not available: the nightly backtest verdicts") \
        or backtest_gate.unavailable_text(got).startswith("Backtest not available: no nightly backtest verdicts")
    assert desk_action.backtest_grade(got, None) == desk_action.NOT_TESTED


def test_a_tampered_file_reads_unreadable_through_verdicts_for(tmp_path, monkeypatch):
    monkeypatch.setattr(risk_rules, "load_config", lambda *_a, **_k: (PROMOTING_RISK, "test"))
    eligible = live_verdict.evaluate(subject(), EVENT, regime(), bundle(), CONFIG)
    root = tmp_path / "data"
    file_with(root, eligible)
    (bv.folder(root) / bv.file_name("OPTION", "INTRADAY_BREAKDOWN", "PE")).write_text("{}", encoding="utf-8")
    i = idea()
    out = backtest_gate.verdicts_for(None, [(i, i.events[0])], now=NOW, root=root)
    assert out[i.events[0].event_id]["code"] == "VERDICT_FILE_UNREADABLE"


def test_a_family_or_symbol_the_night_did_not_evaluate_is_no_evidence(tmp_path):
    root = tmp_path / "data"
    file_with(root, live_verdict.evaluate(subject(), EVENT, regime(), bundle(), CONFIG))
    other = backtest_gate.read_verdict(backtest_gate._idea_dict(idea(symbol="Y")),
                                       {**EVENT, "at": "2026-10-01T10:50:00+05:30"}, PROMOTING_RISK["backtest_gate"],
                                       backtest_gate.read_manifest(root), root)
    assert other["code"] == "NO_VERDICT" and other["evidence_state"] == bv.NO_EVIDENCE
    assert backtest_gate.unavailable_text(other) is None     # "no past evidence", not a data fault


def test_the_judged_exit_comes_from_the_night_file(tmp_path):
    root = tmp_path / "data"
    assert backtest_gate.judged_exit_words(root).startswith("exit unknown")
    file_with(root, live_verdict.evaluate(subject(), EVENT, regime(), bundle(), CONFIG))
    assert backtest_gate.judged_exit_words(root) == "managed exit"


def test_the_holding_modes_and_allow_override_are_gone(tmp_path, monkeypatch):
    assert bv.MODES == ("off", "advisory")
    for name in ("enforce_mode", "holds_for", "Screen", "HOLDING_MODES", "hold_record", "evaluate", "regime_for"):
        assert not hasattr(backtest_gate, name), name
    configured, _ = risk_rules.load_config()
    assert "allow_override" not in configured["backtest_gate"]
    # a config that still says enforce is a labelled INVALID_MODE verdict: the idea is routed as always, never held
    policy = copy.deepcopy(PROMOTING_RISK)
    policy["backtest_gate"]["mode"] = "enforce"
    monkeypatch.setattr(risk_rules, "load_config", lambda *_a, **_k: (policy, "test"))
    store = live_store(tmp_path / "live.sqlite3")
    created = store.save_ideas([idea()])
    assert created[0]["status"] == "PENDING_APPROVAL"
    assert created[0]["payload"]["backtest_gate"]["code"] == "INVALID_MODE"
    with pytest.raises(ValueError):
        live_verdict.write(date(2026, 9, 30), NOW, gate=policy["backtest_gate"])


class FakeReader:
    def __init__(self, cells: list[dict]) -> None:
        self._cells = cells

    def cells(self, version=None):
        return self._cells

    def certification(self, *_a):
        return {"verdict": "CERTIFIED", "approval_ref": "SIMULATED-OWNER-OK", "approved_at": "2026-09-30T00:00:00Z"}

    def latest_demotion(self, *_a):
        return None

    def latest_approval_action(self, *_a):
        return None


def test_the_writer_evaluates_every_family_side_and_symbol_and_isolates_a_failure():
    from ideas.tests.test_backtest_gate import good_cell
    from ideas.tests.verdict_file import Bars
    from shared.session import IST
    from shared.contracts.bar import Bar
    vix = [Bar(b.ts.astimezone(IST), 12.0, 12.5, 11.5, 30.0 - n * 0.06, 0) for n, b in enumerate(daily(100, 0))]
    cache = Bars(None, {"NIFTY 50": daily(26000, -15), "INDIA VIX": vix, "X": daily(2600, -2), "BAD": None})
    run = {"run_id": "r1", "config_version": "v1", "finished_at": "2026-09-30T13:00:00+00:00"}
    gate = {**GATE, "applies_to": ["OPTION"]}
    files = live_verdict.evaluate_all(DECISION, gate, bt=BT, library=CONFIG["library"],
                                      selection=__import__("backtest.selection", fromlist=["load_config"]).load_config(),
                                      root=None, reader=FakeReader([good_cell()]), run=run, status="OK", detail=None,
                                      live_version="v1", manifest_now=None, cache=cache, symbols=["BAD", "X"], now=NOW)
    families = set(CONFIG["library"]["families"])
    assert set(files) == {bv.file_name("OPTION", f, s) for f in families for s in ("CE", "PE")}
    table = files[bv.file_name("OPTION", "INTRADAY_BREAKDOWN", "PE")]
    assert table["X"]["verdict"] == "ELIGIBLE", table["X"]["reasons"]
    assert "event_id" not in table["X"] and table["X"]["session"] == DECISION.isoformat()
    assert table["BAD"]["code"] == "EVALUATION_ERROR"          # one subject's failure, never the file's

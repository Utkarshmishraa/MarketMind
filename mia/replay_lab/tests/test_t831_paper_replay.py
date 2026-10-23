"""T-831 REPLAY scoring of candidate rule versions over recorded sessions: REPLAY rows never enter LIVE scores, fills
labelled TAPE (recorded quote within 60 s) else CANDLE, Holm across candidates, deterministic reruns, the current rules
replay gives the live verdicts, Kite never contacted. SIMULATED fixtures only (no Kite, no orders).
Before T-831 neither orchestrator.paper_replay nor replay_lab.baseline.holm existed."""
from __future__ import annotations

import socket
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from orchestrator import paper_ledger as pl
from orchestrator import paper_replay as pr
from orchestrator import paper_scores as ps
from orchestrator.paper_ledger_router import build_router
from orchestrator.tests.test_paper_ledger import rows_of, session, tape
from orchestrator.tests.test_t236_session_outcomes import DAY
from replay_lab.baseline import expectancy_p_value, holm
from replay_lab.outcomes import load_costs

MIA = Path(__file__).resolve().parents[2]
CFG = {"min_n": 30, "ci_level": 0.95, "bootstrap_samples": 500, "bootstrap_seed": 293}


def replay_rows(ledger) -> dict:
    with ledger.connect() as conn:
        return {(r["rule_version_id"], r["idea_id"]): dict(r) for r in conn.execute("SELECT * FROM paper_replay")}


def no_network(monkeypatch):
    def refuse(*_a, **_k):
        raise AssertionError("network contacted during a REPLAY (Kite must never be called)")
    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)


def test_t831_replay_rows_never_appear_in_live_scores(tmp_path, monkeypatch):
    no_network(monkeypatch)
    s = session(tmp_path)
    ledger = pl.PaperLedger(tmp_path / "ledger.sqlite3")
    pl.run(s, ledger, DAY, load_costs(), tape_roots=[])
    live_before = ps.scores_view(ledger)
    out = pr.run(s, ledger, [DAY], ["current", "t857-cap2-15m"], load_costs(), tape_roots=[])
    assert len(replay_rows(ledger)) == 6 and out["scores"]["status"] == "OK"
    live_after = ps.scores_view(ledger)
    assert live_after["cells"] == live_before["cells"] and live_after["live_rows"] == 3
    assert live_after["excluded_non_live"] == {}                        # REPLAY rows are not even read by LIVE scores
    assert set(rows_of(ledger)) == {"WIN", "LOSS", "EXP"}               # the LIVE table holds LIVE rows only
    assert all(r["provenance"] == "REPLAY" and r["basis"] == "REPLAY" for r in replay_rows(ledger).values())
    # a REPLAY row handed to the LIVE scorer is excluded, never counted
    assert ps.score(list(replay_rows(ledger).values()), CFG)["live_rows"] == 0
    app = FastAPI()
    app.include_router(build_router("unused.sqlite3", ledger))
    api = TestClient(app)
    default = api.get("/api/orchestrator/paper-ledger").json()
    replay = api.get("/api/orchestrator/paper-ledger", params={"kind": "REPLAY"}).json()
    assert default["label"] == "PAPER / SIMULATED" and default["cells"] == live_before["cells"]
    assert replay["label"] == "REPLAY / SIMULATED" and replay["kind"] == "REPLAY"
    assert replay["rule_versions"] == ["current", "t857-cap2-15m"] and {c["rule_version_id"] for c in replay["cells"]} \
        == {"current", "t857-cap2-15m"}
    rows = api.get(f"/api/orchestrator/paper-ledger/sessions/{DAY.isoformat()}", params={"kind": "REPLAY"}).json()
    assert len(rows["items"]) == 6 and all(i["basis"] == "REPLAY" for i in rows["items"])
    assert api.get("/api/orchestrator/paper-ledger", params={"kind": "PAPER"}).status_code == 422


def test_t831_fills_tape_within_60_s_else_candle(tmp_path):
    s = session(tmp_path)
    ledger = pl.PaperLedger(tmp_path / "ledger.sqlite3")
    near = tape(tmp_path / "near", [("10:20:05", 5.2, 5.0), ("10:40:10", 4.1, 4.0)])
    pr.run(s, ledger, [DAY], ["current"], load_costs(), tape_roots=[str(near)])
    loss = replay_rows(ledger)[("current", "LOSS")]
    assert loss["entry_fill"] == 5.2 and loss["entry_fill_basis"] == "TAPE"
    assert loss["exit_fill"] == 4.0 and loss["exit_fill_basis"] == "TAPE" and loss["cost_basis"] == "costs.yaml quoted entry"
    far = tape(tmp_path / "far", [("10:21:05", 5.2, 5.0)])           # 65 s after the entry: outside the window
    pr.run(s, ledger, [DAY], ["current"], load_costs(), tape_roots=[str(far)])
    loss = replay_rows(ledger)[("current", "LOSS")]
    assert loss["entry_fill"] == 5.1 and loss["entry_fill_basis"] == "CANDLE"
    assert loss["exit_fill_basis"] == "CANDLE" and loss["cost_basis"] == "costs.yaml fallback slippage"
    # a REPLAY never fills from the live card's alert quote (that card belongs to the live rules)
    row = {"idea_id": "A", "side": "BUY", "entry": 5.1, "entry_at": "2026-10-06T10:20:00+05:30",
           "journal": {"at_alert": {"ask": 5.3, "bid": 5.0, "quote_as_of": "2026-10-06T10:20:30+05:30"}}}
    assert pl.entry_fill(row, None, alert_quote=False) == (5.1, "CANDLE", None)
    assert pl.entry_fill(row, None) == (5.3, "ALERT_QUOTE", "2026-10-06T10:20:30+05:30")    # LIVE unchanged


def test_t831_holm_known_values():
    # Holm (1979) step-down: sorted p x (m - rank), running max, stop at the first non-rejection
    assert holm({"a": 0.01, "b": 0.02, "c": 0.04}) == {"a": (0.03, True), "b": (0.04, True), "c": (0.04, True)}
    assert holm({"a": 0.04, "b": 0.03}) == {"b": (0.06, False), "a": (0.06, False)}
    assert holm({"a": 0.01, "b": 0.04, "c": 0.03}) == {"a": (0.03, True), "c": (0.06, False), "b": (0.06, False)}
    assert holm({"a": 0.2, "b": None}) == {"a": (0.2, False)}                  # None is not tested


def synthetic(cid, hits, losses, win_r=1.4, loss_r=-1.1):
    out = []
    for i, (outcome, r) in enumerate([("T1_BEFORE_STOP", win_r)] * hits + [("STOP_FIRST", loss_r)] * losses):
        out.append({"rule_version_id": cid, "idea_id": f"{cid}{i}", "session": ("2026-10-15", "2026-10-16")[i % 2],
                    "provenance": "REPLAY", "basis": "REPLAY", "admitted": 1, "family": "F", "source_rule_version": "v@1",
                    "rule_version": "v@1" if cid == "current" else f"v@1+{cid}", "gate_verdict": "HOLD",
                    "outcome": outcome, "status": "CLOSED", "card_entry": 10.0, "stop": 8.0, "target_1": 13.0,
                    "risk_points": 2.0, "gross_r": r + 0.1, "net_r": r, "net_rupees_1_lot": r * 100,
                    "entry_fill_basis": "CANDLE", "exit_fill_basis": "CANDLE", "replay_reason": "x"})
    return out


def test_t831_holm_is_applied_across_the_candidates_scored_together(tmp_path, monkeypatch):
    monkeypatch.setattr(ps, "split_of", lambda sessions: ({s: "development" for s in sessions}, {}))
    rows = (synthetic("current", 15, 15) + synthetic("t857-cap2-15m", 20, 10) + synthetic("t857-cap4-15m", 12, 18)
            + synthetic("t857-nifty-agrees", 3, 3))
    out = ps.score_replay(rows, CFG)
    cells = {c["rule_version_id"]: c for c in out["cells"]}
    raw = {cid: expectancy_p_value([r["net_r"] for r in rows if r["rule_version_id"] == cid],
                                   [r["session"] for r in rows if r["rule_version_id"] == cid], 500, 293)
           for cid in ("t857-cap2-15m", "t857-cap4-15m")}
    expected = holm(raw)
    for cid in raw:
        assert cells[cid]["p_expectancy_le_0"] == raw[cid]
        assert (cells[cid]["holm_p"], cells[cid]["holm_rejected"]) == expected[cid] and cells[cid]["holm_m"] == 2
    assert cells["t857-nifty-agrees"]["status"] == ps.INSUFFICIENT and cells["t857-nifty-agrees"]["holm_p"] is None
    assert cells["current"]["holm_p"] is None and cells["current"]["p_expectancy_le_0"] is not None   # comparison only
    totals = {t["rule_version_id"]: t for t in out["totals"]}
    assert totals["t857-cap2-15m"]["vs_current"]["net_r"] == round((20 * 1.4 - 10 * 1.1) - (15 * 1.4 - 15 * 1.1), 4)


def test_t831_rerun_is_deterministic(tmp_path):
    s = session(tmp_path)
    ledger = pl.PaperLedger(tmp_path / "ledger.sqlite3")
    ids = ["current", "t857-cap2-15m", "t857-nifty-agrees"]
    first = pr.run(s, ledger, [DAY], ids, load_costs(), tape_roots=[])
    before = replay_rows(ledger)
    second = pr.run(s, ledger, [DAY], ids, load_costs(), tape_roots=[])
    assert replay_rows(ledger) == before
    assert [w["fingerprint"] for w in first["written"]] == [w["fingerprint"] for w in second["written"]]
    strip = lambda body: {k: v for k, v in body.items() if k != "note"}
    assert strip(first["scores"]) == strip(second["scores"])
    with ledger.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM paper_replay_runs").fetchone()[0] == 3


def test_t831_current_rules_replay_gives_the_live_verdicts(tmp_path, monkeypatch):
    no_network(monkeypatch)
    s = session(tmp_path)
    ledger = pl.PaperLedger(tmp_path / "ledger.sqlite3")
    pl.run(s, ledger, DAY, load_costs(), tape_roots=[])
    pr.run(s, ledger, [DAY], ["current"], load_costs(), tape_roots=[])
    live, replay = rows_of(ledger), replay_rows(ledger)
    for iid, row in live.items():
        twin = replay[("current", iid)]
        assert twin["admitted"] == 1 and twin["replay_reason"] == "CURRENT_RULES"
        for key in ("outcome", "status", "exit_type", "exit_fill", "gross_r", "rule_version", "family", "gate_verdict"):
            assert twin[key] == row[key], (iid, key)
        assert twin["source_rule_version"] == row["rule_version"] and twin["source_provenance"] == "LIVE"


def test_t831_a_candidate_without_its_preregistration_is_refused(tmp_path):
    candidate = pr.CANDIDATES["t857-cap2-15m"]
    with pytest.raises(ValueError, match="not found"):
        pr.check_preregistration(candidate, tmp_path)
    (tmp_path / candidate.preregistration).parent.mkdir(parents=True)
    (tmp_path / candidate.preregistration).write_text("t857-cap2-15m: rule=cap_same_direction params={\"max_new\": 3}")
    with pytest.raises(ValueError, match="exactly"):
        pr.check_preregistration(candidate, tmp_path)
    pr.check_preregistration(candidate)                                         # the committed document states it
    pr.check_preregistration(pr.CANDIDATES["current"], tmp_path)                # the comparison needs none


def test_t831_cli_refuses_a_missing_database(tmp_path, capsys):
    assert pr.main(["--rule-version", "current", "--sessions", DAY.isoformat(),
                    "--db", str(tmp_path / "absent.sqlite3")]) == pr.EXIT_CONFIG_ERROR
    assert "idea database not found" in capsys.readouterr().err
    assert pr.parse_sessions("2026-10-15..2026-10-17")[-1].isoformat() == "2026-10-17"


def test_t831_no_order_call_in_the_replay_code():
    text = (MIA / "orchestrator" / "paper_replay.py").read_text(encoding="utf-8")
    assert not any(word in text for word in ("place_order", "modify_order", "cancel_order"))


def dicts_in(node):
    if isinstance(node, dict):
        yield node
        node = list(node.values())
    if isinstance(node, list):
        for child in node:
            yield from dicts_in(child)


# -- 23 Oct: why the live check failed (all 198 rows FALLBACK, 0 REPLAY rows) ------------------------------------------
def test_t831_jobs_container_can_find_the_recorded_tape_and_the_replay_is_scheduled():
    import yaml
    compose = yaml.safe_load((MIA.parent / "deploy" / "docker" / "compose.yaml").read_text(encoding="utf-8"))
    # the nightly paper_ledger runs in the jobs container; without this variable session_tape() says UNAVAILABLE
    assert compose["services"]["jobs"]["environment"].get("ORCH_QUOTE_TAPE_DIR") == "/opt/mia/replay_lab/data/live_sessions"
    for name in ("batches.yaml", "settings_registry.yaml"):
        data = yaml.safe_load((MIA / "config" / name).read_text(encoding="utf-8"))
        job = next(j for j in dicts_in(data) if j.get("name") == "paper_replay")
        assert job["module"] == "orchestrator.paper_replay" and "{session}" in job["args"]
        ids = [job["args"][i + 1] for i, a in enumerate(job["args"]) if a == "--rule-version"]
        assert set(ids) == set(pr.CANDIDATES)                      # every pre-registered candidate, scored together


def test_t831_cli_run_stores_replay_rows_and_reports_to_the_batch_runner(tmp_path, monkeypatch):
    import json as _json
    no_network(monkeypatch)
    result = tmp_path / "result.json"
    monkeypatch.setenv("BATCH_RESULT_FILE", str(result))
    session(tmp_path)
    ledger = tmp_path / "ledger.sqlite3"
    assert pr.main(["--rule-version", "current", "--sessions", DAY.isoformat(), "--db", str(tmp_path / "i.sqlite3"),
                    "--ledger", str(ledger), "--tapes"]) == 0
    report = _json.loads(result.read_text(encoding="utf-8"))
    assert report["produced"] == 3 and "REPLAY / SIMULATED" in report["detail"]
    assert len(replay_rows(pl.PaperLedger(ledger))) == 3

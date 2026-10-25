"""T-1850 (alert review phase 3): an alert candidate of the nightly search is a paper_replay rule version of rule
``staged_params``: the staged engine replays a recorded session with that parameter set and its trades are REPLAY rows,
never LIVE. Pre-registered by the candidate grid (config/alert_review.yaml). Fails on the old code: paper_replay only
knew its fixed selection rules (choices=CANDIDATES), so an alert candidate could not be replayed or scored.
Synthetic staged trades only (SIMULATED): no replay data, no network, no order."""
from __future__ import annotations

from datetime import date

import pytest

from orchestrator import paper_ledger as pl
from orchestrator import paper_replay as pr

CID = "WICK_ACTIVATION:activation_filters.close_beyond_range_bars=2"
DAY = date(2026, 10, 22)


def trades_of(overrides: dict, session: str) -> list[dict]:
    bars = overrides["staged"]["activation_filters"]["close_beyond_range_bars"]
    return [{"session": session, "entry_at": f"{session}T10:{10 + i}:00+05:30", "net_rupees": float(100 * bars - 50 * i)}
            for i in range(3)]


def test_an_alert_candidate_is_a_rule_version_from_the_grid():
    c = pr.candidate_of(CID)
    assert c.rule == pr.STAGED_PARAMS and c.preregistration == pr.STAGED_GRID
    assert c.params["overrides"] == {"staged": {"activation_filters": {"close_beyond_range_bars": 2}}}
    pr.check_preregistration(c)   # listed in the grid exactly
    with pytest.raises(KeyError):
        pr.candidate_of("WICK_ACTIVATION:activation_filters.close_beyond_range_bars=9")
    forged = pr.Candidate(CID, "T-1850", pr.STAGED_PARAMS, {"overrides": {"staged": {"stop_atr": 9}}}, pr.STAGED_GRID)
    with pytest.raises(ValueError, match="not in the alert candidate grid"):
        pr.check_preregistration(forged)


def test_its_trades_are_stored_as_replay_rows_and_scored_apart_from_live(tmp_path):
    ledger = pl.PaperLedger(tmp_path / "ledger.sqlite3")
    out = pr.run(None, ledger, [DAY], [CID], None, staged_ledger_of=trades_of)
    assert [(w["rule_version_id"], w["rows"], w["admitted"]) for w in out["written"]] == [(CID, 3, 3)]
    with ledger.read() as conn:
        rows = [dict(r) for r in conn.execute("SELECT * FROM paper_replay ORDER BY idea_id")]
        run = dict(conn.execute("SELECT * FROM paper_replay_runs").fetchone())
    assert {(r["provenance"], r["basis"], r["family"], r["outcome"]) for r in rows} == {("REPLAY", "REPLAY", "STAGED", "STAGED_REPLAY")}
    assert [r["net_rupees_1_lot"] for r in rows] == [200.0, 150.0, 100.0] and all(r["net_r"] is None for r in rows)
    assert rows[0]["replay_reason"] == "STAGED_PARAMS: activation_filters.close_beyond_range_bars=2"
    assert run["preregistration"] == pr.STAGED_GRID and '"rule": "staged_params"' in run["params_json"]
    total = next(t for t in out["scores"]["totals"] if t["rule_version_id"] == CID)
    assert total["net_rupees_1_lot"] == 450.0 and total["entered"] == 3
    with ledger.read() as conn:   # never in the LIVE table that the LIVE scores read
        live = conn.execute("SELECT name FROM sqlite_master WHERE name='paper_ledger'").fetchone()
        assert live is None or conn.execute("SELECT COUNT(*) FROM paper_ledger").fetchone()[0] == 0
    again = pr.run(None, ledger, [DAY], [CID], None, staged_ledger_of=trades_of)   # a rerun replaces, never adds
    assert again["written"][0]["fingerprint"] == out["written"][0]["fingerprint"]


def test_a_staged_candidate_without_the_engine_is_refused(tmp_path):
    with pytest.raises(ValueError, match="needs the staged engine"):
        pr.run(None, pl.PaperLedger(tmp_path / "l.sqlite3"), [DAY], [CID], None)


def test_the_cli_refuses_an_unknown_rule_version(tmp_path, capsys):
    db = tmp_path / "o.sqlite3"
    db.write_bytes(b"")
    assert pr.main(["--rule-version", "no-such-rule", "--sessions", "2026-10-22", "--db", str(db)]) == pr.EXIT_CONFIG_ERROR
    assert "unknown rule version" in capsys.readouterr().err

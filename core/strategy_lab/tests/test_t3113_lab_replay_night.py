"""T-3113: the research strategies S01-S03 had a manual replay tool only; now they run every night in the after-close
chain on the DEVELOPMENT sessions (the holdout and the embargo never reach a result), each result carries its strategy's
current spec version, and every try is a trial-ledger row. SIMULATED trades and paths; fixed clock; no Kite, no
network, no orders. Fails on the old code (no run_night, no --night)."""
from __future__ import annotations

import json
from datetime import date, datetime
from pathlib import Path

import yaml

from ideas.ideas.series import IST
from strategy_lab import replay
from strategy_lab.spec import load_specs

NIGHT = date(2026, 11, 12)
EVENING = datetime(2026, 11, 12, 20, 0, tzinfo=IST)


def _split(sessions):
    return {"rule": "SIMULATED", "development": sessions[:-6], "embargo": sessions[-6:-4], "holdout": sessions[-4:]}


def test_the_night_run_reads_development_sessions_only_and_names_each_current_version(tmp_path, monkeypatch):
    sessions = replay.night_sessions(NIGHT, 20)
    assert len(sessions) == 20 and sessions[-1] == NIGHT.isoformat()
    dev_day, holdout_day = sessions[2], sessions[-1]
    asked = []

    def fake_replay(path, specs, first, last):
        asked.append((first, last))
        mk = lambda day, r: replay.Trade("S01_ORB", "SIM", day, "LONG", 100.0, 99.0, 100.0 + r, r,   # noqa: E731
                                         "TARGET" if r > 0 else "STOP")
        return [mk(dev_day, 1.0), mk(holdout_day, -1.0)], {("S01_ORB", "no setup"): 3}
    monkeypatch.setattr(replay, "replay_symbol", fake_replay)
    ledger = tmp_path / "trials.jsonl"

    report = replay.run_night(NIGHT, paths=[Path("SIM.json")], out_dir=tmp_path / "lab", ledger=ledger, now=EVENING,
                              split=_split, keep=20)

    dev = _split(sessions)["development"]
    assert asked == [(date.fromisoformat(dev[0]), date.fromisoformat(dev[-1]))]   # never asked past the development end
    s01 = report["results"]["S01_ORB"]
    assert s01["n"] == 1 and s01["mean_r"] == 1.0                                # the holdout trade never counted
    specs, _ = load_specs()
    assert {sid: row["version"] for sid, row in report["results"].items()} == {s: v.version for s, v in specs.items()}
    assert report["split"]["holdout_sessions_excluded"] == 4 and report["label"] == replay.LABEL
    kept = json.loads((tmp_path / "lab" / "lab_replay-latest.json").read_text(encoding="utf-8"))
    assert kept == json.loads((tmp_path / "lab" / f"lab_replay-{NIGHT.isoformat()}.json").read_text(encoding="utf-8"))
    rows = [json.loads(line) for line in ledger.read_text(encoding="utf-8").splitlines()]
    assert sorted(r["family"] for r in rows) == sorted(f"LAB:{sid}" for sid in specs)
    assert all(r["scope"] == "RESEARCH" for r in rows)


def test_the_night_run_never_runs_in_market_hours(tmp_path, monkeypatch):
    monkeypatch.setattr(replay, "replay_symbol", lambda *a: (_ for _ in ()).throw(AssertionError("ran in session")))
    out = replay.run_night(NIGHT, paths=[Path("SIM.json")], out_dir=tmp_path, ledger=tmp_path / "t.jsonl",
                           now=datetime(2026, 11, 12, 11, 0, tzinfo=IST), split=_split, keep=20)
    assert out["status"] == "DEFERRED" and not list(tmp_path.glob("*.json"))


def test_the_after_close_chain_runs_it():
    root = Path(__file__).resolve().parents[2]
    jobs = {j["name"]: j for j in yaml.safe_load((root / "config" / "batches.yaml").read_text(encoding="utf-8"))["jobs"]}
    job = jobs["lab_strategies_replay"]
    assert job["module"] == "strategy_lab.replay" and job["args"] == ["--night", "{session}"]
    assert job["schedule"]["after_close_minutes"] == 30 and job["kite_heavy"] is True

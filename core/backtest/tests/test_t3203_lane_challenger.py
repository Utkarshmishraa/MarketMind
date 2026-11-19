"""T-3203 (owner 7 Nov 2026 nightly loop): the options lane's nightly challenger. The tuning loop is faked (its own
tests are test_tuning_scorecard); here: the challenger is chosen on development days and judged on held-out days against
the live rule, it is recorded in the night's file and the existing research registries, it yields to a running backtest
and to a full machine, and it NEVER writes a setting. Fails on the old code: no challenger module or job existed."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from backtest.research import challenger, registry

SESSION = "2026-11-12"
DAYS = ["2026-11-02", "2026-11-03", "2026-11-04", "2026-11-05", "2026-11-06", "2026-11-09", "2026-11-11", "2026-11-12"]
CONFIG = Path(challenger.__file__).resolve().parents[2] / "config"


def fig(base, stress, a_day=4.0):
    return {"base": base, "stress": stress, "a_day": a_day, "alerts": 12, "days": 3}


def results(proposal: bool = True) -> dict:
    live = {"key": "live", "words": "regime router (live) | no quality filter | exit plan", "dev": fig(900, -4000),
            "holdout": fig(300, -2500), "passes": False, "rank": None}
    leader = {"key": "abc123def456", "words": "regime router (live) | premium >= Rs 20 | exit close",
              "dev": fig(3100, 1100), "holdout": fig(3200, 1500) if proposal else fig(-200, -900),
              "passes": proposal, "rank": 1}
    return {"days": DAYS, "dev": DAYS[:5], "holdout": DAYS[5:], "walk_forward": {"base": 10, "stress": 5},
            "live": live, "leaders": [leader], "proposals": [leader] if proposal else [], "candidates": 4800}


def tree_hash(folder: Path) -> str:
    h = hashlib.sha256()
    for p in sorted(folder.rglob("*")):
        if p.is_file():
            h.update(str(p.relative_to(folder)).encode())
            h.update(p.read_bytes())
    return h.hexdigest()


@pytest.fixture
def night(tmp_path, monkeypatch):
    out, data, reg = tmp_path / "scorecards", tmp_path / "data", tmp_path / "registry"
    (out / challenger.MATRIX_DIR).mkdir(parents=True)
    data.mkdir()
    (out / challenger.MATRIX_DIR / "2026-11-12-matrix.csv").write_text("session,entry\n2026-11-12,10\n", encoding="utf-8")
    monkeypatch.setenv("MM_RESEARCH_REGISTRY", str(reg))
    monkeypatch.delenv("BATCH_RESULT_FILE", raising=False)
    monkeypatch.setattr(challenger.os, "nice", lambda n: 0, raising=False)
    return tmp_path, out, data, reg


def run(out, data, *, tune=None, yielding=lambda: None, extra=()):
    calls = []

    def fake_tune(args):
        calls.append(args)
        return "# report", {"results": results(), "scored": []}
    code = challenger.main(["--session", SESSION, "--data-dir", str(data), "--out", str(out), "--register", *extra],
                           tune=tune or fake_tune, yielding=yielding, lock=lambda root: (None, True))
    return code, calls


def test_the_challenger_is_judged_on_held_out_days_against_the_live_rule():
    beats = challenger.challenge(results(True), SESSION, "hash")
    assert beats["verdict"] == challenger.BEATS and beats["held_out"] == DAYS[5:] and beats["development"] == DAYS[:5]
    assert not set(beats["held_out"]) & set(beats["development"])           # held out of every choice
    assert beats["challenger"]["holdout"]["stress"] > beats["live"]["holdout"]["stress"]
    assert "approval" in beats["decision"] and "nothing applied" in beats["decision"]
    holds = challenger.challenge(results(False), SESSION, "hash")
    assert holds["verdict"] == challenger.HOLDS and holds["challenger"]["key"] == "abc123def456"   # recorded, not adopted
    assert "live rule stays" in holds["decision"]
    assert "beats the live rule" in challenger.plain(beats) and "no lane challenger beat" in challenger.plain(holds)


def test_the_night_runs_tuning_on_the_newest_matrix_and_records_the_challenger_in_the_registries(night):
    tmp, out, data, reg = night
    (out / challenger.MATRIX_DIR / "2026-11-10-matrix.csv").write_text("old\n", encoding="utf-8")
    code, calls = run(out, data)
    assert code == 0 and len(calls) == 1
    assert Path(calls[0].csv).name == "2026-11-12-matrix.csv" and calls[0].session == SESSION   # T-3496: no rolling --holdout
    body = json.loads((out / challenger.OUT_DIR / f"{SESSION}.json").read_text(encoding="utf-8"))
    assert body["verdict"] == challenger.BEATS and body["matrix"]["sha256"] and body["live_rule_hash"]
    assert (out / challenger.OUT_DIR / f"{SESSION}.md").read_text(encoding="utf-8") == "# report"
    exp = registry.read("experiments", reg)
    assert [e["name"] for e in exp] == [f"lane-challenger-{SESSION}"]
    assert exp[0]["validation"] == registry.INDEPENDENT and exp[0]["judged_on"] == DAYS[5:]
    strategies = registry.read("strategies", reg)
    assert [(s["id"], s["maturity"]) for s in strategies] == [("lane-challenger-abc123def456", "CANDIDATE")]
    # the next night's same challenger adds an experiment row, never a second strategy version
    code = challenger.main(["--session", "2026-11-13", "--data-dir", str(data), "--out", str(out), "--register"],
                           tune=lambda a: ("#", {"results": results(), "scored": []}), yielding=lambda: None,
                           lock=lambda root: (None, True))
    assert code == 0 and len(registry.read("experiments", reg)) == 2 and len(registry.read("strategies", reg)) == 1


def test_the_challenger_never_writes_live_config_or_anything_outside_its_folders(night):
    tmp, out, data, reg = night
    before_config = tree_hash(CONFIG)
    before_files = {p for p in tmp.rglob("*") if p.is_file()}
    code, _ = run(out, data)
    assert code == 0
    assert tree_hash(CONFIG) == before_config                                 # no setting changed
    written = {p for p in tmp.rglob("*") if p.is_file()} - before_files
    from backtest.core import input_guard
    lock = data / input_guard.INPUT_LOCK          # T-4095: the one file in the data root, the shared input lock itself
    assert lock in written and lock.read_text(encoding="utf-8").count("lane challenger") == 1
    written -= {lock}
    assert written and all(str(p).startswith((str(out / challenger.OUT_DIR), str(reg))) for p in written)


def test_a_challenger_that_beats_the_live_rule_still_writes_no_setting(night, monkeypatch):
    """Even the winning night opens no config file for writing (every write is recorded; none under core/config)."""
    tmp, out, data, reg = night
    targets = []
    real_write, real_replace = Path.write_text, challenger.os.replace

    def write_text(self, *a, **k):
        targets.append(Path(self))
        return real_write(self, *a, **k)

    def replace(src, dst):
        targets.append(Path(dst))
        return real_replace(src, dst)
    monkeypatch.setattr(Path, "write_text", write_text)
    monkeypatch.setattr(challenger.os, "replace", replace)
    code, _ = run(out, data)
    assert code == 0 and challenger.read(out, SESSION)["verdict"] == challenger.BEATS
    assert targets and not any(CONFIG in t.resolve().parents for t in targets)


def test_it_yields_to_a_running_backtest_or_a_full_machine_and_records_why(night):
    tmp, out, data, reg = night
    code, calls = run(out, data, yielding=lambda: "a backtest run still holds the run lock (another backtest run)")
    assert code == 0 and calls == []                                          # nothing run
    body = challenger.read(out, SESSION)
    assert body["verdict"] == challenger.YIELDED and "run lock" in body["reason"]
    assert registry.read("experiments", reg) == []
    # the lock taken between the probe and the start: still a yield
    code = challenger.main(["--session", SESSION, "--data-dir", str(data), "--out", str(out)],
                           tune=lambda a: pytest.fail("tuned without the lock"), yielding=lambda: None,
                           lock=lambda root: (None, False))
    assert code == 0 and challenger.read(out, SESSION)["verdict"] == challenger.YIELDED


def test_it_reads_the_stored_bars_under_the_input_lock_and_yields_while_they_are_rewritten(night):
    """T-4095: old code tuned on the stored bars with no input lock, so the settled-close re-read could rewrite them
    under it. It holds the lock shared for the whole tuning, and yields when the re-read holds it."""
    from backtest.core import input_guard
    tmp, out, data, reg = night
    args = ["--session", SESSION, "--data-dir", str(data), "--out", str(out)]
    writer = input_guard.take(data, exclusive=True, role=input_guard.WRITER)
    code = challenger.main(args, tune=lambda a: pytest.fail("tuned while the stored bars were being rewritten"),
                           yielding=lambda: None, lock=lambda root: (None, True))
    body = challenger.read(out, SESSION)
    assert code == 0 and body["verdict"] == challenger.YIELDED and "settled close re-read" in body["reason"]
    writer.close()
    seen = []

    def tune(a):
        seen.append(input_guard.holder(data)["role"])                         # held while the tuning reads
        assert input_guard.take(data, exclusive=True, role=input_guard.WRITER) is None
        return "# report", {"results": results(), "scored": []}
    code = challenger.main(args, tune=tune, yielding=lambda: None, lock=lambda root: (None, True))
    assert code == 0 and seen == ["lane challenger"] and input_guard.holder(data) is None   # released after it


def test_memory_room_uses_the_rebuild_guards_readings():
    assert challenger.memory_reason(memory=lambda: (5000.0, 6000.0), vm_free=lambda: 9000.0, vm_floor=1500.0)
    assert challenger.memory_reason(memory=lambda: (1000.0, 6000.0), vm_free=lambda: 900.0, vm_floor=1500.0)
    assert challenger.memory_reason(memory=lambda: (1000.0, 6000.0), vm_free=lambda: 9000.0, vm_floor=1500.0) is None
    assert challenger.memory_reason(memory=lambda: None, vm_free=lambda: None, vm_floor=1500.0) is None


def test_no_matrix_table_is_a_recorded_quiet_night(night):
    tmp, out, data, reg = night
    for p in (out / challenger.MATRIX_DIR).glob("*.csv"):
        p.unlink()
    code, calls = run(out, data)
    assert code == 0 and calls == [] and challenger.read(out, SESSION)["verdict"] == challenger.NO_INPUT


def test_the_job_runs_after_the_lane_scorecard_under_the_night_hold_with_a_timeout():
    from jobs.jobs import load_settings
    jobs = load_settings().jobs
    names = [j.name for j in jobs]
    job = jobs[names.index("lane_challenger")]
    assert names.index("lane_challenger") == names.index("lane_scorecard") + 1
    assert job.module == "backtest.research.challenger" and job.night_hold and job.timeout_seconds == 3600
    assert job.argv(__import__("datetime").date(2026, 11, 12)) == ["--session", "2026-11-12", "--register"]
    assert challenger.WAIT_MAX_SECONDS < job.timeout_seconds

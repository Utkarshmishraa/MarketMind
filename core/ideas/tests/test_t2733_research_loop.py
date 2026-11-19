"""T-2733: the nightly research loop (ideas/research_loop.py). Fixed data, fixed clocks, fake evaluators: the search runs
on development folds through backtest.tools.param_search (holdout rows dropped while the trades file is read, never
prepared), within its night and per-family budgets, resumable; the drift maths; the job order (search -> drift ->
report, and its place in the after-close chain); owner approve / reject / roll back as versioned rows; a viewer and a
tokenless write are refused. Fails on the old code: no research loop, no candidates, no owner approval route existed."""
from __future__ import annotations

import json
import math
import tempfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest
import yaml

from backtest.tools import param_search as ps
from ideas import research_loop as rl
from ideas import research_drift
from ideas.paper_ledger import PaperLedger, ledger_path

NOW = datetime(2026, 11, 4, 20, 0, tzinfo=timezone(timedelta(hours=5, minutes=30)))   # after the close, fixed
CONFIG_DIR = Path(__file__).resolve().parents[2] / "config"


def _sessions(n: int) -> list[str]:
    out, d = [], date(2024, 1, 1)
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d.isoformat())
        d += timedelta(days=1)
    return out


def _trades(path: Path, families=(("FAM_A", "CE"), ("FAM_B", "PE")), n=160) -> list[str]:
    sessions = _sessions(n)
    with path.open("w", encoding="utf-8") as f:
        for s in sessions:
            for fam, side in families:
                f.write(json.dumps({"session": s, "layer": "MODELLED", "interval": "5minute", "family": fam,
                                    "side": side, "symbol": "X", "horizon_sessions": 1}) + "\n")
    return sessions


class Mono:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


def _fake_eval(items, v, block, costs, rule):
    """Deterministic fold results: the rule in force loses, 'T1 at 1.5 R' wins in every fold, the rest are noise."""
    good = v == {**ps.BASELINE, "t1_r": 1.5}
    base = v == ps.BASELINE
    mean = 0.3 if good else -0.1 if base else 0.01 * ((hash(json.dumps(v, sort_keys=True)) % 7) - 3)
    folds = {f"f{k}": [20, round(20 * (mean + (0.02 if k % 2 else -0.02)), 4)] for k in range(3)}
    return {"blocks": {"warmup": [40, 0.0], **folds}, "unlabelled": 0,
            "moments": {"n": 60, "mean": mean, "sd": 0.5, "skew": 0.0, "kurt": 3.0}}


@pytest.fixture
def search_env(tmp_path, monkeypatch):
    from backtest.core import load_config
    from backtest.splits import load_validation
    trades = tmp_path / "trades.jsonl"
    sessions = _trades(trades)
    prepared: list[str] = []
    mono = Mono()

    def fake_prepare(rows, load_bars, rate, minutes=5, dev_sessions=None, workers=1):
        prepared.extend(r["session"] for r in rows)
        mono.t += 60.0 * float(fake_prepare.minutes)   # preparation time counts against the night budget
        return [{"key": f"{r['family']}|{r['session']}", "row": r, "bars": []} for r in rows]
    fake_prepare.minutes = 1
    monkeypatch.setattr(ps, "prepare", fake_prepare)
    monkeypatch.setattr(ps, "cache_loader", lambda root, config: (lambda symbol: {}))
    monkeypatch.setattr(ps, "evaluate", _fake_eval)
    validation = load_validation()

    def run(history=(), max_minutes=60.0, max_trials=40, families=(("FAM_A", "CE"), ("FAM_B", "PE"))):
        return rl.search_step(session="2026-11-04", families=list(families), trades=trades, root=tmp_path / "root",
                              out_dir=tmp_path / "loop", history=list(history), config=load_config(), costs={},
                              rule="stop_first", validation=validation, max_minutes=max_minutes, max_trials=max_trials,
                              seed=1154, fold_sessions=20, min_trades=30, min_fold_trades=5, monotonic=mono,
                              now=lambda: NOW, held=lambda at: False)
    (tmp_path / "root").mkdir()
    return {"run": run, "prepared": prepared, "sessions": sessions, "mono": mono, "prepare": fake_prepare,
            "tmp": tmp_path}


# ── the search: development only, budgets, resume, candidates ──────────────────────────────────────────────────────
def test_the_search_never_prepares_a_holdout_session_and_finds_the_real_improvement(search_env):
    out = search_env["run"]()
    rows = {r["family"]: r for r in out["families"]}
    assert rows["FAM_A"]["state"] == rows["FAM_B"]["state"] == "DONE"
    holdout_from = rows["FAM_A"]["holdout_from"]
    assert holdout_from and holdout_from in search_env["sessions"]
    assert any(s >= holdout_from for s in search_env["sessions"])               # the file holds holdout rows ...
    assert search_env["prepared"] and max(search_env["prepared"]) < holdout_from  # ... none was ever prepared
    assert rows["FAM_A"]["dropped_not_development"] > 0
    ids = [c for c in out["candidates"] if c["family"] == "FAM_A"]
    assert [c["changed"] for c in ids] == [{"t1_r": 1.5}]                          # only the real edge passes BH
    c = ids[0]
    assert c["status"] == "CANDIDATE" and c["expected"]["benefit_r"] == pytest.approx(0.4, abs=1e-6)
    assert c["variant"] == {**ps.BASELINE, "t1_r": 1.5} and c["uncertainty"]["fdr_pass"] is True
    assert any("Modelled option prices" in r for r in c["reasons_to_reject"])
    assert any("exit levels" in r for r in c["reasons_to_reject"])


def test_resume_never_repeats_a_trial_and_the_trial_budget_is_per_family(search_env):
    first = search_env["run"](max_trials=25)
    assert all(r["run"]["done"] == 25 for r in first["families"])
    second = search_env["run"](history=[{"session": "2026-11-03", "search": first}], max_trials=25)
    for r in second["families"]:
        assert r["run"]["skipped_resume"] == 25 and r["run"]["done"] == 25
        ledger = Path(search_env["tmp"]) / "loop" / "search" / second["trades_fingerprint"] / f"{r['family']}_{r['side']}"
        trial_ids = [json.loads(x)["trial_id"] for x in (ledger / "trials.jsonl").read_text().splitlines()
                     if json.loads(x)["status"] == "DONE"]
        assert len(trial_ids) == len(set(trial_ids)) == 50                        # no duplicated trial


def test_preparation_counts_against_the_night_budget_and_the_rest_waits(search_env):
    search_env["prepare"].minutes = 50
    out = search_env["run"](max_minutes=45)
    states = [(r["family"], r["state"]) for r in out["families"]]
    assert states[1] == ("FAM_B", "WAITING_BUDGET")                                # the night's 45 min are gone
    assert out["families"][0]["run"]["done"] == 0                                  # cancelled at once, recorded
    assert out["budget"]["minutes_used"] >= 45


def test_least_recently_searched_family_goes_first():
    history = [{"session": "2026-11-03", "search": {"families": [{"family": "A", "side": "CE", "state": "DONE"}]}},
               {"session": "2026-11-02", "search": {"families": [{"family": "B", "side": "PE", "state": "DONE"}]}}]
    assert rl.plan_families([("A", "CE"), ("B", "PE"), ("C", "CE")], history) == [("C", "CE"), ("B", "PE"), ("A", "CE")]


def test_the_freeze_stops_the_search_before_any_family(search_env, tmp_path):
    from backtest.core import load_config
    from backtest.splits import load_validation
    out = rl.search_step(session="2026-11-04", families=[("FAM_A", "CE")], trades=tmp_path / "trades.jsonl",
                         root=tmp_path / "root", out_dir=tmp_path / "loop", history=[], config=load_config(), costs={},
                         rule="stop_first", validation=load_validation(), max_minutes=60, max_trials=5, seed=1,
                         fold_sessions=20, min_trades=30, min_fold_trades=5, now=lambda: NOW, held=lambda at: True)
    assert out["families"][0]["state"] == "STOPPED_FREEZE" and not search_env["prepared"]


# ── drift maths ────────────────────────────────────────────────────────────────────────────────────────────────────
def test_cluster_mean_and_gap_test_by_hand():
    assert research_drift.cluster_mean([("a", 1.0), ("b", 3.0)]) == {"n": 2, "sessions": 2, "mean": 2.0, "se": 1.0}
    assert research_drift.cluster_mean([("a", 1.0), ("a", 3.0)])["se"] is None                # one session: no spread
    t = research_drift.gap_test({"mean": 0.0, "se": 1.0}, 1.96, 0.0)
    assert t["gap"] == -1.96 and t["z"] == -1.96 and t["p"] == pytest.approx(0.05, abs=1e-3)


def _unit(s, family, side, regime, net_r, rupees=None, prov="PAPER"):
    return {"session": s, "family": family, "side": side, "regime": regime, "triggered": True, "net_r": net_r,
            "net_rupees": rupees, "at": f"{s}T10:00:00+05:30", "provenance": prov}


def test_drift_flags_a_real_gap_against_the_same_days_and_not_a_small_one():
    days = _sessions(10)
    day = {s: 0.05 * (k % 3) for k, s in enumerate(days)}      # a session-level spread (the clustered error)
    paper = [_unit(s, "BAD", "CE", "TREND_UP", -0.5 + day[s] + 0.1 * (i % 3)) for s in days for i in range(4)]
    paper += [_unit(s, "OK", "PE", "RANGE", 0.1 + day[s] + 0.1 * (i % 3)) for s in days for i in range(4)]
    replay = [_unit(s, "BAD", "CE", "TREND_UP", 0.2 + day[s] + 0.1 * (i % 3), prov="REPLAY") for s in days for i in range(4)]
    replay += [_unit(s, "OK", "PE", "RANGE", 0.12 + day[s] + 0.1 * (i % 3), prov="REPLAY") for s in days for i in range(4)]
    out = research_drift.drift(paper, replay, {"families": []}, min_n=30, q=0.10)
    rows = {(r["family"], r["regime"]): r for r in out["rows"]}
    bad, ok = rows[("BAD", "ALL")], rows[("OK", "ALL")]
    assert bad["basis"] == "REPLAY_SAME_SESSIONS" and bad["unit"] == "R"
    assert bad["gap"] == pytest.approx(-0.7) and bad["significant"] and bad["direction"] == "worse"
    assert "larger than chance explains" in bad["sentence"] and "40 ideas" in bad["sentence"]
    assert not ok["significant"] and "within what chance explains" in ok["sentence"]
    assert out["tested"] == 4 and out["flagged"] == 2                               # BAD: ALL + its one regime
    assert out["rows"][0]["significant"]                                            # flagged rows first


def test_drift_falls_back_to_the_backtest_and_says_too_few():
    days = _sessions(10)
    paper = [_unit(s, "FAM", "CE", "TREND_DOWN", -0.2, rupees=-500.0 + 50 * (i % 2)) for s in days for i in range(3)]
    backtest = {"families": [{"family": "FAM", "side": "CE", "trades": 900, "expectancy_rs": 200.0,
                              "expectancy_ci": [150.0, 250.0],
                              "by_regime": [{"regime": "TREND_DOWN", "trades": 100, "expectancy_rs": 100.0}]}]}
    out = research_drift.drift(paper, [], backtest, min_n=30, q=0.10)
    rows = {r["regime"]: r for r in out["rows"]}
    assert rows["ALL"]["basis"] == "BACKTEST_FAMILY" and rows["ALL"]["unit"] == "rupees"
    se = 50.0 / NormalDistZ()
    assert rows["ALL"]["reference"]["se"] == pytest.approx(se, rel=1e-4)
    assert rows["TREND_DOWN"]["basis"] == "BACKTEST_REGIME"
    assert rows["TREND_DOWN"]["reference"]["se"] == pytest.approx(se * math.sqrt(9), rel=1e-4)
    few = research_drift.drift(paper[:10], [], backtest, min_n=30, q=0.10)
    assert {r["status"] for r in few["rows"]} == {"INSUFFICIENT_SAMPLE"} and few["tested"] == 0


def NormalDistZ():
    from statistics import NormalDist
    return NormalDist().inv_cdf(0.975)


# ── the night: step order and the chain ────────────────────────────────────────────────────────────────────────────
def test_the_night_runs_search_then_drift_then_report_and_stores_one_row(tmp_path):
    ledger = PaperLedger(tmp_path / "x-paper-ledger.sqlite3")
    calls = []

    def search(history):
        calls.append("search")
        return {"families": [{"family": "F", "side": "CE", "state": "DONE", "run": {"done": 3}}],
                "candidates": [{"candidate_id": "a" * 16, "family": "F", "side": "CE"}]}
    body = rl.run_night(ledger, "2026-11-04", search=search, now=lambda: NOW, monotonic=Mono(),
                        backtest_source=lambda: {"families": []}, proof=lambda key: None,
                        matrix=lambda history: {"timeframes": []})
    assert [s["name"] for s in body["steps"]] == list(rl.STEPS) and all(s["state"] == "DONE" for s in body["steps"])
    assert calls == ["search"] and body["report"]["candidates"] == ["a" * 16]
    assert any("1 of 1 families searched" in line for line in body["report"]["lines"])
    assert rl.body_of(ledger, "2026-11-04")["session"] == "2026-11-04"
    failing = rl.run_night(ledger, "2026-11-05", search=lambda h: 1 / 0, now=lambda: NOW, monotonic=Mono(),
                           backtest_source=lambda: {"families": []}, proof=None)
    assert [(s["name"], s["state"]) for s in failing["steps"]] == [("search", "FAILED"), ("matrix", "SKIPPED"),
                                                                   ("drift", "DONE"), ("report", "DONE")]   # goes on


def test_t3862_a_crashed_family_search_fails_the_job_in_plain_words(tmp_path, monkeypatch, capsys):
    # 17 Nov 2026 00:36: the 44 EMA pullback CE / PE searches crashed (a FAILED family row) while the job said SUCCESS
    import ideas.paper_ledger as pl
    from ideas import performance
    db = tmp_path / "trading.sqlite3"
    db.write_bytes(b"")
    crash = "AttributeError: 'types.SimpleNamespace' object has no attribute 'expiry_at'"
    body = {"steps": [{"name": n, "state": "DONE"} for n in rl.STEPS], "candidates": [], "drift": {"flagged": 0},
            "search": {"families": [{"family": "INTRADAY_44EMA_PULLBACK", "side": "CE", "state": "FAILED", "reason": crash},
                                    {"family": "FAM_B", "side": "PE", "state": "DONE"}]},
            "matrix": {"timeframes": [{"timeframe": "5m", "state": "DONE"}]}}
    jobs = []
    monkeypatch.setattr(ps, "freeze_held", lambda now: False)
    # T-4138: an empty data root (no backtest trades file), never a stand-in a lazily imported module copies
    monkeypatch.setenv("MIA_BACKTEST_DATA_DIR", str(tmp_path / "no-backtest-data"))
    monkeypatch.setattr(performance, "backtest_families", lambda source: {"status": "EMPTY"})
    monkeypatch.setattr(rl, "run_night", lambda *a, **k: body)
    monkeypatch.setattr(pl, "report_job", lambda *a, **k: jobs.append(k.get("detail")))
    assert rl.main(["night", "--session", "2026-11-16", "--db", str(db)]) == 1
    line = ("FAILED: the search for INTRADAY_44EMA_PULLBACK CE crashed (" + crash + ")")
    assert line in jobs[0] and line in capsys.readouterr().out
    body["search"]["families"][0]["state"] = "DONE"                        # nothing crashed: SUCCESS as before
    assert rl.main(["night", "--session", "2026-11-16", "--db", str(db)]) == 0 and "FAILED" not in jobs[1]
    assert rl.crashed_lines({"matrix": {"timeframes": [{"timeframe": "D", "state": "FAILED", "reason": "x"}]}}) == [
        "the strategy matrix slice D crashed (x)"]


def test_the_job_sits_after_the_backtest_and_outcomes_and_before_the_chain_summary():
    jobs = yaml.safe_load((CONFIG_DIR / "batches.yaml").read_text(encoding="utf-8"))["jobs"]
    names = [j["name"] for j in jobs]
    i = names.index("research_loop")
    assert names[i + 1:names.index("chain_summary")] == ["fo_bhavcopy_fetch"]   # T-3606: the NSE fetch that never waits goes last
    assert all(names.index(n) < i for n in ("backtest_run", "backtest_certify", "outcome_records", "paper_replay"))
    job = jobs[i]
    assert job["module"] == "ideas.research_loop" and job["schedule"]["hold"] == "night" and job["kite_heavy"]
    args = job["args"]
    assert float(args[args.index("--max-minutes") + 1]) * 60 < job["timeout_seconds"]   # the budget ends first


# ── owner decisions: versioned, reversible, owner only ─────────────────────────────────────────────────────────────
@pytest.fixture
def repo(tmp_path):
    from ideas.ideas.persistence_migrations import ensure_persistence_schema
    from ideas.storage import Repository
    r = Repository(tmp_path / "o.sqlite3")
    ensure_persistence_schema(r.database_path)
    return r


def _cand(cid, family="F", side="CE", t1=1.5):
    return {"candidate_id": cid, "family": family, "side": side, "session": "2026-11-04", "changed": {"t1_r": t1},
            "variant": {**ps.BASELINE, "t1_r": t1}, "expected": {"objective_r": 0.2, "baseline_r": -0.1,
                                                                   "benefit_r": 0.3}, "status": "CANDIDATE"}


def _night(ledger, session, cands):
    rl.write_body(ledger, {"schema": rl.SCHEMA, "session": session, "built_at": NOW.isoformat(), "steps": [],
                           "candidates": cands})


def test_approve_makes_a_version_and_roll_back_restores_the_one_before(repo, tmp_path):
    ledger = PaperLedger(tmp_path / "l.sqlite3")
    _night(ledger, "2026-11-03", [_cand("0" * 16)])
    _night(ledger, "2026-11-04", [_cand("1" * 16), _cand("2" * 16, t1=2.0), _cand("3" * 16, family="G")])
    with pytest.raises(rl.Refused):
        rl.approve(repo, ledger, "0" * 16, "owner on this PC")                       # an earlier night's
    assert rl.effective_config(repo, "F", "CE")["candidate_id"] is None             # nothing applies by itself
    v1 = rl.approve(repo, ledger, "1" * 16, "owner on this PC")
    assert v1["version"] == 1 and v1["applies"]["changed"] == {"t1_r": 1.5} and v1["by"] == "owner on this PC"
    with pytest.raises(rl.Refused):
        rl.approve(repo, ledger, "1" * 16, "owner on this PC")                       # already approved
    v2 = rl.approve(repo, ledger, "2" * 16, "owner on this PC")
    assert v2["version"] == 2 and rl.effective_config(repo, "F", "CE")["candidate_id"] == "2" * 16
    view = {c["candidate_id"]: c["status"] for c in rl.view(repo, ledger)["candidates"]}
    assert view == {"1" * 16: "REPLACED", "2" * 16: "APPROVED", "3" * 16: "CANDIDATE"}
    v3 = rl.rollback(repo, "F", "CE", "owner on this PC")
    assert v3["version"] == 3 and v3["action"] == "ROLLED_BACK" and v3["applies"]["candidate_id"] == "1" * 16
    v4 = rl.rollback(repo, "F", "CE", "owner on this PC")
    assert v4["applies"]["candidate_id"] is None and v4["applies"]["label"].startswith("the rule in force")
    with pytest.raises(rl.Refused):
        rl.rollback(repo, "F", "CE", "owner on this PC")                             # nothing older
    statuses = {c["candidate_id"]: c["status"] for c in rl.view(repo, ledger)["candidates"]}
    assert statuses == {"1" * 16: "ROLLED_BACK", "2" * 16: "ROLLED_BACK", "3" * 16: "CANDIDATE"}
    rl.reject(repo, ledger, "3" * 16, "owner on this PC", "too fragile")
    assert {c["candidate_id"]: c["status"] for c in rl.view(repo, ledger)["candidates"]}["3" * 16] == "REJECTED"
    with pytest.raises(rl.Refused):
        rl.approve(repo, ledger, "3" * 16, "owner on this PC")                       # rejected stays rejected
    history = rl.view(repo, ledger)["configs"][0]["history"]
    assert [h["action"] for h in history] == ["APPROVED", "APPROVED", "ROLLED_BACK", "ROLLED_BACK"]


def test_a_viewer_and_a_tokenless_write_are_refused_and_the_owner_approves():
    from fastapi.testclient import TestClient
    from ideas.api import create_app
    from ideas.tests.test_runtime import make_settings
    from shared.observability.service_token import HEADER, LOOPBACK_WRITE_HEADER
    with tempfile.TemporaryDirectory() as directory:
        db = Path(directory) / "api.sqlite3"
        with TestClient(create_app(make_settings(db, insight=False))) as client:
            _night(PaperLedger(ledger_path(db)), "2026-11-04", [_cand("4" * 16)])
            owner = {HEADER: client.headers[HEADER], LOOPBACK_WRITE_HEADER: "1"}
            client.headers.pop(LOOPBACK_WRITE_HEADER)
            path = f"/api/ideas/research-loop/candidates/{'4' * 16}/approve"
            seen = client.get("/api/ideas/research-loop").json()
            assert seen["status"] == "OK" and seen["candidates"][0]["status"] == "CANDIDATE"   # a viewer reads
            refused = client.post(path)
            assert refused.status_code == 403 and refused.json()["detail"] == "View only from this device"
            client.headers.pop(HEADER)
            assert client.post(path).status_code == 401                                        # no service token
            assert client.get("/api/ideas/research-loop").json()["configs"] == []              # nothing stored
            done = client.post(path, headers=owner)
            assert done.status_code == 200 and done.json()["config"]["version"] == 1
            assert "Live cards still use the config files" in done.json()["live_cards"]
            assert client.post(path, headers=owner).status_code == 409                         # already approved
            back = client.post("/api/ideas/research-loop/configs/F/CE/rollback", headers=owner)
            assert back.status_code == 200 and back.json()["config"]["applies"]["candidate_id"] is None


def test_the_daily_summary_carries_the_morning_report(tmp_path):
    from ideas import performance
    from ideas.outcome_records import ensure_schema
    ledger = PaperLedger(tmp_path / "l.sqlite3")
    with ledger.connect() as conn:
        ensure_schema(conn)
        conn.execute("INSERT INTO research_summaries (kind, period, session, built_at, body_json) VALUES (?,?,?,?,?)",
                     ("daily", "2026-11-04", "2026-11-04", NOW.isoformat(), json.dumps({"session": "2026-11-04"})))
    rl.write_body(ledger, {"session": "2026-11-04", "built_at": NOW.isoformat(), "report": {"lines": ["x"]}})
    assert performance.summary_view(ledger, "daily")["research_loop"] == {"lines": ["x"]}

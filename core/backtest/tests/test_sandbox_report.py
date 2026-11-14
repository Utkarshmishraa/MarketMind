"""T-1391 (Test a day 6/8): the report of a simulated day, on a SIMULATED fixture run folder (fixture data only).

The fixture: a "live" decisions store (what live stored on 22 Oct) and a run folder as backtest.sandbox.run_day
writes it (sandbox/orchestrator.sqlite3 made by the live IdeaStore on the simulated clock, events.jsonl from
run_day.collect, manifest.json with one DATA_GAP). Ideas, sandbox vs live:
  BOTH    same entry bar, T1 first on both sides, live saw it 90 s later          -> SAME
  LOSS    stop first in the sandbox, time exit live                               -> OUTCOME
  TIMING  entered on the 10:40 bar in the sandbox, the 10:45 bar live            -> TIMING
  GAPPED  sandbox only, its contract has a DATA_GAP in the manifest              -> SANDBOX_ONLY / DATA_GAP
  HELD    sandbox only, held out of the alerts (notify off), time exit           -> SANDBOX_ONLY / UNEXPLAINED
  LONLY   live only, stop first                                                  -> LIVE_ONLY / UNEXPLAINED
Before T-1391 backtest.sandbox.report did not exist, so every test here failed."""
from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

from ideas import clock as clk
from ideas.ideas.lifecycle import Idea
from ideas.ideas.series import IST
from ideas.ideas.store import IdeaStore
from backtest.sandbox import report as rp
from backtest.sandbox import run_day

DAY = date(2026, 10, 22)
MIA = Path(__file__).resolve().parents[2]
LEVELS = dict(stop=4.2, targets=[6.0, 6.5, 7.2], reasons=["t"])
GATE = {"verdict": "HOLD", "code": "NOT_CERTIFIED", "mode": "advisory", "reason": "no certification"}


def at(hm: str) -> datetime:
    return datetime.combine(DAY, datetime.strptime(hm, "%H:%M").time(), IST)


def idea(idea_id, symbol, steps, status, family="STAGED_BREAKOUT", **extra) -> Idea:
    contract = {"tradingsymbol": f"{symbol}26OCT105CE", "instrument_token": 9, "underlying": symbol,
                "expiry": "2026-10-27", "strike": 105.0, "option_type": "CE", "lot_size": 100, "exchange": "NFO",
                "label": f"{symbol} OCT 105 CE", "strike_display": "105", "expiry_display": "27 Oct 2026"}
    made = Idea(idea_id=idea_id, kind="OPTION", symbol=symbol, side="BUY", family=family, horizon="OPTION", entry=5.1,
                entry_at=at(steps[0][1]), stop=4.2, targets=[6.0, 6.5, 7.2], reasons=["fixture reason"],
                opened_session=DAY, contract=contract, status=status)
    for kind, hm, price, detail in steps:
        made.emit(kind, at(hm), price, **detail)
    for key, value in extra.items():
        setattr(made, key, value)
    return made


def act(hm: str):
    return ("ACTIVATED", hm, 5.1, dict(LEVELS, backtest_gate=GATE))


def t1(hm: str):
    return ("TARGET_1_HIT", hm, 6.0, dict(final=False, new_stop=5.1, return_pct=17.6))


def stop(hm: str):
    return ("STOP_HIT", hm, 4.2, dict(targets_hit=0, return_pct=-17.6))


def time_exit(hm: str):
    return ("TIME_EXIT", hm, 5.0, dict(return_pct=-2.0))


def save(store: IdeaStore, items: list[tuple[Idea, int]]) -> None:
    """Each idea saved when it was seen: its first event's bar + ``lag`` seconds (on the simulated clock)."""
    for made, lag in items:
        seen = made.events[0].at + timedelta(seconds=lag)
        with clk.use(clk.ManualClock(seen)):
            store.save_ideas([made], detected_at=seen)


def build_fixture(root: Path) -> dict:
    live_store = root / "live_store" / "orchestrator.sqlite3"
    live = IdeaStore(live_store, "LIVE")
    live.initialize()
    save(live, [(idea("BOTH", "X", [act("10:20"), t1("10:30")], "ACTIVE"), 95),
                (idea("LOSS", "L", [act("11:00"), time_exit("15:15")], "CLOSED", family="OTHER_FAM"), 5),
                (idea("TIMING", "T", [act("10:45")], "ACTIVE"), 5),
                (idea("LONLY", "W", [act("14:00"), stop("14:10")], "CLOSED"), 5)])
    # the after-close backup the run reads: one file (no -wal / -shm beside it), made with SQLite's backup API
    live_db = root / "live" / "orchestrator.sqlite3"
    live_db.parent.mkdir()
    src, dst = sqlite3.connect(run_day.ro_uri(live_store), uri=True), sqlite3.connect(live_db)
    try:
        src.backup(dst)
        dst.execute("PRAGMA journal_mode = DELETE")
    finally:
        src.close()
        dst.close()
    run = root / "run"
    sandbox = IdeaStore(run / run_day.SANDBOX_DB, "LIVE")   # the live store on a copy, as run_day runs it
    sandbox.initialize()
    save(sandbox, [(idea("BOTH", "X", [act("10:20"), t1("10:30")], "ACTIVE"), 5),
                   (idea("LOSS", "L", [act("11:00"), stop("11:20")], "CLOSED", family="OTHER_FAM"), 5),
                   (idea("TIMING", "T", [act("10:40")], "ACTIVE"), 5),
                   (idea("GAPPED", "G", [act("12:00"), stop("12:10")], "CLOSED"), 5),
                   (idea("HELD", "H", [act("13:00"), time_exit("15:15")], "CLOSED", notify=False,
                         silent_reasons={"*": {"reason": "min_score", "cap": None}}), 5)])
    start, end = at("09:15"), at("15:30")
    events = run_day.collect(run / run_day.SANDBOX_DB, start)
    label = f"SIMULATED: replay of {DAY}"
    with (run / "events.jsonl").open("w", encoding="utf-8") as handle:
        handle.write(json.dumps({"label": label, "schema": run_day.SCHEMA, "events": len(events)}) + "\n")
        for row in events:
            handle.write(json.dumps(row, sort_keys=True, default=str) + "\n")
    data = root / "data"
    data.mkdir()
    manifest = {"schema": run_day.SCHEMA, "label": f"{label} (TEST / HISTORICAL REPLAY, not live)",
                "session": DAY.isoformat(), "window": {"start": start.isoformat(), "end": end.isoformat()},
                "status": "DATA_GAP", "aborted": None,
                "inputs": {"orchestrator_db": str(live_db), "data_dir": str(data)},
                "data_gaps": [{"key": "bars:G26OCT105CE", "detail": "no 1-minute bars recorded", "state": "DATA_GAP"},
                              {"key": "quotes:tape", "detail": "no quote tape recorded", "state": "DATA_GAP"},
                              {"key": "catalogue:NFO:tick_size", "detail": "not in the snapshot", "state": "DATA_GAP"}],
                "sim": run_day.counts(events), "live": {"label": "LIVE RECORD (read-only)", "ideas_opened": 4},
                "passes": {"total": 75, "fast": 375, "slow": 75, "failed": []}, "timing": {"wall_seconds": 1.0},
                "events": len(events), "fingerprint": run_day.fingerprint(events), "guard_violations": []}
    (run / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return {"root": root, "run": run, "live_db": live_db, "events": events}


def files_outside(root: Path, run: Path) -> dict:
    return {str(p): (p.stat().st_size, p.stat().st_mtime_ns) for p in root.rglob("*")
            if p.is_file() and run not in p.parents}


@pytest.fixture(scope="module")
def made(tmp_path_factory):
    """One CLI run (its own process: the report installs the sandbox guard on the run folder)."""
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("OPTION_PAPER_ONLY", "false")   # the fixture's option alerts: the T-2018 switch (its own tests) is off
        from ideas.tests.test_backtest_gate_advisory import committed_gate_mode
        committed_gate_mode(mp, "advisory")         # no gate cache here: T-2077 (its own tests) would hold every entry
        from ideas.alerts import service as alert_service
        tiers = alert_service.inbox_tiers()          # T-3200's alert filter (its own tests) is off: this compares the fixture's counts
        mp.setattr(alert_service, "inbox_tiers", lambda: {**(tiers or {}), "alert_filter": None})
        fx = build_fixture(tmp_path_factory.mktemp("sandbox_report"))
    before = files_outside(fx["root"], fx["run"])
    live_bytes = fx["live_db"].read_bytes()
    # the fixture's alerts are option ideas: the T-2018 paper-only switch (its own tests) is off for this report
    env = {**os.environ, "PYTHONPATH": str(MIA), "PYTHONDONTWRITEBYTECODE": "1", "OPTION_PAPER_ONLY": "false"}
    done = subprocess.run([sys.executable, "-m", "backtest.sandbox.report", "--run", str(fx["run"])],
                          cwd=MIA, env=env, capture_output=True, text=True, timeout=600)
    assert done.returncode == 0, done.stderr[-3000:]
    fx["after"], fx["before"] = files_outside(fx["root"], fx["run"]), before
    fx["live_unchanged"] = fx["live_db"].read_bytes() == live_bytes
    fx["report"] = json.loads((fx["run"] / rp.REPORT_JSON).read_text(encoding="utf-8"))
    fx["md"] = (fx["run"] / rp.REPORT_MD).read_text(encoding="utf-8")
    return fx


def test_sandbox_report_totals_match_the_fixture(made):
    r = made["report"]
    sim = r["sim"]["trades"]
    assert [a["idea_id"] for a in r["sim"]["alerts"]] == ["BOTH", "TIMING", "LOSS", "GAPPED", "HELD"]
    assert {k: sim["totals"][k] for k in ("ideas", "entered", "hit_t1", "hit_stop", "neither", "open", "priced")} == \
        {"ideas": 5, "entered": 5, "hit_t1": 1, "hit_stop": 2, "neither": 1, "open": 1, "priced": 3}
    rupees = {a["idea_id"]: a["paper"]["net_rupees_1_lot"] for a in r["sim"]["alerts"]}
    assert rupees["BOTH"] is None and rupees["TIMING"] is None          # still open: no booked figure
    assert rupees["LOSS"] < -90 and rupees["GAPPED"] == rupees["LOSS"]  # 1 lot of 100 from 5.10 to 4.20, after costs
    assert sim["totals"]["net_rupees_1_lot"] == round(rupees["LOSS"] + rupees["GAPPED"] + rupees["HELD"], 2)
    assert sim["exit_types"] == {"OPEN": 2, "STOP_HIT": 2, "TIME_EXIT": 1}
    fam = sim["by_family"]
    assert fam["OTHER_FAM"]["hit_stop"] == 1 and fam["OTHER_FAM"]["paper_effect"] == "HURT"
    assert fam["STAGED_BREAKOUT"]["entered"] == 4 and fam["STAGED_BREAKOUT"]["hit_t1"] == 1
    # one day: never a rate, never a Holm test
    assert all(c["score"]["status"] == "INSUFFICIENT_SAMPLE" and c["score"]["hit_rate"] is None for c in fam.values())
    assert all(c["holm"]["p_adjusted"] is None for c in fam.values())
    held = {a["idea_id"]: a for a in r["sim"]["alerts"]}["HELD"]
    assert held["shown"] is False and held["held_reason"] == "min_score" and held["rule_check"] == []
    assert sim["held_counterfactual"]["entered"] == 1 and sim["held_counterfactual"]["neither"] == 1
    assert sim["held_counterfactual"]["label"].startswith("HELD alerts were not shown")
    assert set(sim["by_alert_filter"]) == {"SHOWN", f"HELD: {held['held_reason']}"}
    # the rule check, the gate verdict and the flaw tags of each alert come from the existing code
    both = {a["idea_id"]: a for a in r["sim"]["alerts"]}["BOTH"]
    # the backtest gate judges stock ideas only (risk.yaml backtest_gate.applies_to): an option alert reads N/A
    assert both["backtest_gate"]["verdict"] == "N/A" and both["facts"]["reasons"] == ["fixture reason"]
    assert both["rule_check"] and all(c["rule"] and c["verdict"] for c in both["rule_check"])
    assert r["sim"]["rule_check"]["rows"] == sum(len(a["rule_check"]) for a in r["sim"]["alerts"])
    assert both["flaw_tags"] and {t["status"] for t in both["flaw_tags"]} <= {"TAGGED", "CLEAR", "UNAVAILABLE"}
    assert r["sim"]["flaw_tags"]["by_tag"]
    # the DATA_GAP list, counted by kind
    assert r["data_gaps"]["state"] == "DATA_GAP" and r["data_gaps"]["total"] == 3
    assert r["data_gaps"]["by_kind"] == {"bars": 1, "quotes": 1, "catalogue:NFO": 1}


def test_sandbox_report_diff_buckets(made):
    diff = made["report"]["diff"]
    by = {(row["sim_idea_id"] or row["live_idea_id"]): row for row in diff["rows"]}
    assert {k: by[k]["class"] for k in by} == {"BOTH": "SAME", "LOSS": "OUTCOME", "TIMING": "TIMING",
                                               "GAPPED": "SANDBOX_ONLY", "HELD": "SANDBOX_ONLY",
                                               "LONLY": "LIVE_ONLY"}
    assert by["GAPPED"]["cause"] == "DATA_GAP" and "bars:G26OCT105CE" in by["GAPPED"]["differences"][0]
    assert by["HELD"]["cause"] == "UNEXPLAINED" and by["LONLY"]["cause"] == "UNEXPLAINED"
    assert diff["counts"] == {"SAME": 1, "TIMING": 1, "LEVELS": 0, "OUTCOME": 1, "ALERT_DIFF": 0, "LIVE_DEFECT": 0,
                              "SANDBOX_ONLY": 2, "LIVE_ONLY": 1}
    assert diff["in_both"] == 3
    # the time difference: live saw BOTH 90 s after the sandbox (same bar); live latency is said, not hidden
    assert by["BOTH"]["live_later_by_s"] == 90.0 and by["BOTH"]["same_entry_bar"]
    assert diff["latency"]["pairs"] == 2 and diff["latency"]["live_later_by_s_max"] == 90.0
    assert "bar close" in diff["latency"]["note"] and "restarts" in diff["restart_note"]
    assert by["LOSS"]["sim_outcome"] == "STOP_FIRST" and by["LOSS"]["live_outcome"] == "EXPIRED"
    # a long live silence while the sandbox recorded events is listed (restart or quiet market), never hidden.
    # T-3549: 8 (was 9): a silent (INFO) close of an idea no longer resolves its entry alert at once (it stays, with
    # its CLOSED update), so that alert's RESOLVED event is not in the run
    assert {"from": "2026-10-22T11:00:05+05:30", "to": "2026-10-22T14:00:05+05:30", "minutes": 180.0,
            "sandbox_events_inside": 8} in diff["quiet_live_windows"]


def test_sandbox_report_never_mixes_live_and_sim_figures(made):
    r = made["report"]
    assert r["label"] == "SIMULATED: replay of 2026-10-22, not live; figures are paper results" and r["simulated"]
    assert made["md"].splitlines()[0] == "# SIMULATED: replay of 2026-10-22, not live; figures are paper results"
    assert all(a["basis"] == rp.SIM_BASIS for a in r["sim"]["alerts"] + r["sim"]["watch_only"])
    assert all(a["basis"] == rp.LIVE_BASIS for a in r["live"]["alerts"])
    assert r["sim"]["trades"]["basis"] == rp.SIM_BASIS and r["live"]["trades"]["basis"] == rp.LIVE_BASIS
    assert r["sim"]["manifest_counts"]["basis"] == rp.SIM_BASIS and r["live"]["manifest_counts"]["basis"] == rp.LIVE_BASIS
    sim_ids = {a["idea_id"] for a in r["sim"]["alerts"]}
    live_ids = {a["idea_id"] for a in r["live"]["alerts"]}
    assert "LONLY" not in sim_ids and "GAPPED" not in live_ids and "HELD" not in live_ids
    live = r["live"]["trades"]["totals"]
    assert (live["entered"], live["hit_t1"], live["hit_stop"], live["neither"]) == (4, 1, 1, 1)
    assert live["net_rupees_1_lot"] != r["sim"]["trades"]["totals"]["net_rupees_1_lot"]
    # the live outcome of LOSS (time exit) is reported as live, the sandbox's (stop) as simulated
    sim_loss = {a["idea_id"]: a for a in r["sim"]["alerts"]}["LOSS"]
    live_loss = {a["idea_id"]: a for a in r["live"]["alerts"]}["LOSS"]
    assert (sim_loss["outcome"], live_loss["outcome"]) == ("STOP_FIRST", "EXPIRED")
    assert "LIVE RECORD" in made["md"] and "SIMULATED" in made["md"]


def test_sandbox_report_writes_nothing_outside_the_run_folder(made):
    assert made["after"] == made["before"] and made["live_unchanged"]
    written = {p.relative_to(made["run"]).parts[0] for p in made["run"].rglob("*") if p.is_file()}
    assert written <= {"sandbox", "events.jsonl", "manifest.json", rp.REPORT_MD, rp.REPORT_JSON, rp.WORK}
    assert (made["run"] / rp.WORK / "live_snapshot" / "live_day.sqlite3").is_file()


def test_sandbox_report_refuses_a_folder_that_is_not_simulated(tmp_path):
    (tmp_path / "manifest.json").write_text(json.dumps({"label": "LIVE RECORD"}), encoding="utf-8")
    (tmp_path / "events.jsonl").write_text(json.dumps({"label": "LIVE"}) + "\n", encoding="utf-8")
    with pytest.raises(SystemExit, match="not a SIMULATED run folder"):
        rp.load_run(tmp_path)


def test_sandbox_report_without_a_live_record_says_so(tmp_path):
    fx = build_fixture(tmp_path)
    fx["live_db"].unlink()
    report = rp.build(fx["run"])
    assert report["diff"] is None and report["live"] is None
    assert report["live_unavailable"]["status"] == "UNAVAILABLE"
    assert "Not compared: no live record" in (fx["run"] / rp.REPORT_MD).read_text(encoding="utf-8")
    assert report["sim"]["trades"]["totals"]["entered"] == 5

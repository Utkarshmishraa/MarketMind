"""T-1492 (release-gate stage): restart mid-session over a recorded store, on the SIMULATED fixture day.

Live 23 Oct 2026 13:27: a deploy restarted the decisions service mid-session and the stored option ideas were derived
again and re-sent. The options alert lane (owner 8 Nov 2026) alerts once per trigger and keeps its record in the store,
so a restart must neither fail a pass nor alert the same trigger twice. This stage runs the fixture day 09:15-09:50
through the run_day sandbox (the lane alerts the pinned My strategy signal of the 09:30 candle at 09:45), stops, and
continues 09:50-10:15 with a fresh service over the same sandbox store (``--resume-from``): the fresh process sees the
same signal again (its in-memory state is new) and the lane must not send it again. The setup judgement is pinned as in
test_lane_day.py; a run is its own process, so the pin is applied by running test_lane_day.py as the script.
Fixture data only; no Kite, no network, no orders."""
from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

import test_lane_day
from test_lane_day import FAMILY, premium
from test_run_day import CORE, SESSION, make_day, write_json


def start(day, out: Path, begin: str, end: str, *extra) -> subprocess.CompletedProcess:
    env = {**os.environ, "PYTHONPATH": str(CORE), "PYTHONDONTWRITEBYTECODE": "1", "OPTION_PAPER_ONLY": "false"}
    return subprocess.run([sys.executable, test_lane_day.__file__, "--date", SESSION.isoformat(), "--out", str(out),
                           "--orchestrator-db", str(day.db), "--data-dir", str(day.data), "--start", begin, "--end", end,
                           "--allow-during-freeze", *extra],
                          cwd=CORE, env=env, capture_output=True, text=True, timeout=600)


def finish(done: subprocess.CompletedProcess, out: Path) -> tuple[dict, list[dict], list[dict]]:
    assert done.returncode == 0, done.stderr[-3000:]
    passes = [json.loads(line) for line in (out / "passes.jsonl").read_text(encoding="utf-8").splitlines()[1:]]
    lane = [json.loads(line) for line in (out / "lane.jsonl").read_text(encoding="utf-8").splitlines()[1:] if line.strip()]
    return json.loads((out / "manifest.json").read_text(encoding="utf-8")), passes, lane


@pytest.fixture(scope="module")
def day_runs(tmp_path_factory):
    root = tmp_path_factory.mktemp("restart")
    day = make_day(root, ban_list_loaded=True)
    write_json(day.data / "universe" / "options_minute" / "NIFTY26OCT22600CE.json",
               {"symbol": "NIFTY26OCT22600CE", "kind": "OPTION", "instrument_token": 9000, "interval": "minute",
                "source": "KITE_HISTORICAL", "capture": "FETCHED_AFTER_SESSION", "candles": premium()})
    test_lane_day.write_previous_oi(day.data)   # review C F-1: the bar-priced quote's open interest estimate
    morning, afternoon = root / "morning", root / "afternoon"
    first = finish(start(day, morning, "09:15", "09:50"), morning)
    second = finish(start(day, afternoon, "09:50", "10:15", "--resume-from", str(morning)), afternoon)
    return {"root": root, "morning": first, "afternoon": second}


def failures(manifest: dict, passes: list[dict]) -> list[str]:
    out = [f"pass {p['sim_at']} {p['lane']}: {p['error']}" for p in passes if p.get("error")]
    out += [f"card {p['sim_at']}: {p['card_errors']}" for p in passes if p.get("card_errors")]
    out += [f"lane: {e}" for e in manifest["option_lane"]["errors"]]
    if manifest["passes"]["history_conflicts"]:
        out.append(f"history conflicts: {manifest['passes']['history_conflicts']}")
    return out


def family_rows(run: Path) -> tuple[list[tuple], int]:
    with sqlite3.connect(run / "sandbox" / "orchestrator.sqlite3") as conn:
        events = conn.execute("SELECT e.idea_id, e.type, e.event_id FROM idea_events e JOIN ideas i ON i.idea_id = e.idea_id"
                              " WHERE i.family = ? ORDER BY e.rowid", (FAMILY,)).fetchall()
        ideas = conn.execute("SELECT COUNT(*) FROM ideas WHERE family = ?", (FAMILY,)).fetchone()[0]
    return events, ideas


def alerted(lane: list[dict]) -> list[dict]:
    return [r for r in lane if r["family"] == FAMILY and r["state"] == "ALERTED"]


def test_restart_midday_morning_alerts_the_trigger_once(day_runs):
    manifest, passes, lane = day_runs["morning"]
    assert manifest["status"] != "ABORTED" and failures(manifest, passes) == []
    assert len(alerted(lane)) == 1 and alerted(lane)[0]["bar_close_at"].startswith("2026-10-22T09:45")
    events, ideas = family_rows(day_runs["root"] / "morning")
    assert ideas == 1 and events


def test_restart_midday_the_fresh_service_continues_and_never_alerts_it_again(day_runs):
    manifest, passes, lane = day_runs["afternoon"]
    assert manifest["resumed_from"] == str(day_runs["root"] / "morning") and manifest["status"] != "ABORTED"
    assert failures(manifest, passes) == []
    assert alerted(lane) == []                         # the same trigger seen again after the restart: no second alert
    morning_events, _ = family_rows(day_runs["root"] / "morning")
    events, ideas = family_rows(day_runs["root"] / "afternoon")
    assert ideas == 1 and events[:len(morning_events)] == morning_events   # stored under the ids it was stored with
    assert "IDEA_WITHDRAWN" not in {t for _, t, _ in events}

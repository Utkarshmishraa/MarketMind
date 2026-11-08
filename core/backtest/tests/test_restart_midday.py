"""T-1492 (release-gate stage): restart mid-session over a recorded store, on the SIMULATED fixture day.

Live 23 Oct 2026 13:27: a deploy restarted the decisions service mid-session with a stricter APPROACHING rule; the new
code re-derived the stored staged ideas without their stored notice, their positional event ids shifted and the staged
saves failed ("event_id already exists") until the revert. This stage runs the fixture day 09:15-13:00 through the run_day
sandbox, stops, and continues 13:00-15:30 with a fresh service over the same sandbox store (``--resume-from``), and
asserts every pass completes with no store / inbox ValueError and no history conflict.

The first half runs the previous release's code path (positional event ids, the APPROACHING rule before T-1430), so
the store holds pre-T-1491 rows when the candidate takes over, as it did live. A run is its own process (the sandbox
guard's audit hook cannot be removed), so a code path is applied by running this file as a script: ``python
test_restart_midday.py <code path> <run_day args>``. Fixture data only; no Kite, no network, no orders."""
from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
from datetime import timedelta
from pathlib import Path

import pytest

from test_run_day import MIA, SESSION, ist, make_day, write_json

LEVEL, BELOW, ABOVE = 22410.0, 22390.0, 22450.0   # the fixture's previous-day high (ATR ~200)


def minutes() -> list[tuple[float, float, float, float, int]]:
    """09:15-15:30: 09:16 trades through the previous-day high and closes back below it (the 23 Oct NIFTY pattern: a
    notice by the old rule, none by the T-1430 rule); 20 points short until 10:00, then above it all day (WATCHLIST)."""
    out = [(22300.0, 22304.0, 22296.0, 22300.0, 1000)]
    out.append((BELOW, LEVEL + 2, BELOW - 2, BELOW, 1000))
    for m in range(2, 376):
        p = BELOW if m < 45 else ABOVE
        out.append((p, p + 3, p - 3, p, 1000))
    return out


def premium() -> list[list]:
    """NIFTY 27 Oct 22300 CE 1-minute candles (IST 09:15-15:30): up to 216 by the WATCHLIST, a pullback to 200, then a
    push through the 5-minute high (IDEA, ACTIVATED) that holds."""
    rows = []
    for m in range(0, 376):
        p = 180 + m * 0.6 if m < 61 else 200.0 if m < 71 else 240.0
        t = ist("09:15") + timedelta(minutes=m)
        rows.append([t.strftime("%Y-%m-%dT%H:%M:%S+0530"), p, p + 0.5, p - 0.5, p, 2000])
    return rows


def start(day, out: Path, begin: str, end: str, code: str, *extra) -> subprocess.Popen:
    env = {**os.environ, "PYTHONPATH": str(MIA), "PYTHONDONTWRITEBYTECODE": "1"}
    return subprocess.Popen([sys.executable, __file__, code, "--date", SESSION.isoformat(), "--out", str(out),
                             "--orchestrator-db", str(day.db), "--data-dir", str(day.data), "--start", begin,
                             "--end", end, "--allow-during-freeze", *extra],
                            cwd=MIA, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)


def finish(run: subprocess.Popen, out: Path) -> tuple[dict, list[dict]]:
    _, err = run.communicate(timeout=300)
    assert run.returncode == 0, err[-3000:]
    passes = [json.loads(line) for line in (out / "passes.jsonl").read_text(encoding="utf-8").splitlines()[1:]]
    return json.loads((out / "manifest.json").read_text(encoding="utf-8")), passes


@pytest.fixture(scope="module")
def day_runs(tmp_path_factory):
    """The morning once (previous release), then both afternoons over copies of its store, side by side: the
    candidate, and the 23 Oct 13:27 build (the pre-fix behaviour this stage must catch)."""
    root = tmp_path_factory.mktemp("restart")
    day = make_day(root, minutes(), ban_list_loaded=True, extra_contracts=((22300, "CE"),))
    write_json(day.data / "minute_history" / "minute" / "NIFTY26OCT22300CE.json",
               {"symbol": "NIFTY26OCT22300CE", "kind": "OPTION", "instrument_token": 9002, "interval": "minute",
                "candles": premium()})
    morning = root / "morning"
    first = finish(start(day, morning, "09:15", "13:00", "previous"), morning)
    runs = {code: start(day, root / code, "13:00", "15:30", code, "--resume-from", str(morning))
            for code in ("candidate", "prefix")}
    return {"root": root, "morning": first, **{code: finish(run, root / code) for code, run in runs.items()}}


def failures(manifest: dict, passes: list[dict], run: Path) -> list[str]:
    """Every sign of the 23 Oct failure: a failed pass, a card that failed inside a pass (P3 isolates it), a store
    history conflict, a ValueError in the engine log."""
    out = [f"pass {p['sim_at']} {p['lane']}: {p['error']}" for p in passes if p.get("error")]
    out += [f"card {p['sim_at']}: {p['card_errors']}" for p in passes if p.get("card_errors")]
    if manifest["passes"]["history_conflicts"]:
        out.append(f"history conflicts: {manifest['passes']['history_conflicts']}")
    log = (run / "engine.log").read_text(encoding="utf-8", errors="replace") if (run / "engine.log").exists() else ""
    out += [line for line in log.splitlines() if "ValueError" in line or "already exists" in line][:5]
    return out


def stored(run: Path) -> list[tuple[str, str, str]]:
    with sqlite3.connect(run / "sandbox" / "orchestrator.sqlite3") as conn:
        return conn.execute("SELECT idea_id, type, event_id FROM idea_events WHERE idea_id != 'carried'"
                            " ORDER BY rowid").fetchall()


def test_restart_midday_morning_stores_a_noticed_entry(day_runs):
    first, passes = day_runs["morning"]
    assert first["status"] != "ABORTED" and failures(first, passes, day_runs["root"] / "morning") == []
    assert [t for _, t, _ in stored(day_runs["root"] / "morning")] == ["APPROACHING", "WATCHLIST", "IDEA", "ACTIVATED"]


def test_restart_midday_candidate_continues_with_no_store_errors(day_runs):
    second, passes = day_runs["candidate"]
    assert second["resumed_from"] == str(day_runs["root"] / "morning") and second["status"] != "ABORTED"
    assert second["passes"]["fast"] == 150 and second["passes"]["slow"] == 30
    assert failures(second, passes, day_runs["root"] / "candidate") == []
    # the stored idea goes on under the ids it was stored with: nothing withdrawn, replaced or re-sent
    assert stored(day_runs["root"] / "candidate")[:4] == stored(day_runs["root"] / "morning")
    # T-2348 (owner 30 Oct: flat by close): the afternoon runs to the plan exit (15:15), where the open option idea is
    # closed as a TIME_EXIT (PLAN_EXIT) - the only new event after the restart, and its exit notice the only new inbox
    # row; nothing withdrawn, and no idea card re-sent
    events, inbox = second["sim"]["idea_events"], second["sim"]["inbox"]
    assert "IDEA_WITHDRAWN" not in events and set(events) <= {"TIME_EXIT"}
    # the options alert lane runs in the replay too: each final decision of it is its own Desk row (lane.jsonl)
    from backtest.sandbox.lane_pass import read_lane
    lane_rows = sum(r["state"] in ("ALERTED", "REFUSED", "NO_CONTRACT", "NO_LEVELS")
                    for r in read_lane(day_runs["root"] / "candidate"))
    assert inbox.get("OPTION_IDEA", 0) == events.get("TIME_EXIT", 0) + lane_rows
    assert [t for _, t, _ in stored(day_runs["root"] / "candidate")[4:]] == ["TIME_EXIT"] * events.get("TIME_EXIT", 0)


def test_restart_midday_catches_the_23_oct_problem(day_runs):
    """Pre-fix behaviour simulated: the afternoon is the 23 Oct 13:27 build (stricter detection, not stored-aware,
    positional event ids). The stage fails on it: the stored idea is in history conflict and replaced."""
    second, passes = day_runs["prefix"]
    assert failures(second, passes, day_runs["root"] / "prefix") != []
    assert second["sim"]["idea_events"].get("IDEA_WITHDRAWN") == 1


# ----------------------------------------------------------------------------- code paths (run as a script)

def positional_ids() -> None:
    """Event ids before T-1491: by list position, no stored-id adoption."""
    from ideas.ideas import lifecycle, store
    positional = lambda idea_id, family, type_, at, index, earlier: lifecycle.stable_id(idea_id, type_, index)  # noqa: E731
    lifecycle.event_id_for = store.event_id_for = positional
    store.adopt_stored_ids = lambda idea, stored: idea


def previous() -> None:
    """The release before T-1430 / T-1491: positional ids, the old APPROACHING rule (first window within distance)."""
    from ideas.ideas import staged
    positional_ids()
    staged.find_approaching = lambda prev, bars, side, rule, params, symbol="", stored_at=None: staged._approach_scan(
        prev, bars, side, rule, params, symbol, strict=False)


def prefix() -> None:
    """The 23 Oct 13:27 build: the stricter rule for every notice (not stored-aware), positional ids."""
    from ideas.ideas import staged
    positional_ids()
    strict = staged.find_approaching
    staged.find_approaching = lambda prev, bars, side, rule, params, symbol="", stored_at=None: strict(
        prev, bars, side, rule, params, symbol, None)


if __name__ == "__main__":
    path, argv = sys.argv[1], sys.argv[2:]
    from ideas.alerts import service as alert_service
    tiers = alert_service.inbox_tiers()   # T-3200's alert filter (its own tests) is off in every code path: this stage reads restart continuity
    alert_service.inbox_tiers = lambda: {**(tiers or {}), "alert_filter": None}
    {"candidate": lambda: None, "previous": previous, "prefix": prefix}[path]()
    from backtest.sandbox import run_day
    sys.exit(run_day.main(argv))

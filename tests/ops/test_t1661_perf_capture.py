"""T-1661 part B (owner 24 Oct 2026: "capture slowness automatically"): the watchdog's dev perf capture.

Before: nothing measured the live app between deploys and nobody was told when a page or read got slow. Now the host
watchdog (deploy/docker/watchdog.py -> deploy/docker/perf_capture.py), only while ops.conf PERF_CAPTURE_ENABLED=1,
starts the read-only perf probe every 30 minutes, prunes local-data/perf-probe to one day, and keeps ONE board ticket per
slow page / read / API (2 probes in a row, or part A's /api/ideas/operations/slow for 15 min), updated instead of duplicated,
with one "recovered" note after 24 h (never closed). The board is a FIXTURE repo with its own task database, through
the real scripts/tasks.py; the real board is never touched. No Docker, no WSL, no browser.
"""
from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

pytestmark = pytest.mark.usefixtures("git_sandbox")   # tasks.py asks git for HEAD (T-1628: sandboxed)
ROOT = Path(__file__).resolve().parents[2]
TASKS = ROOT / "scripts" / "tasks.py"


def _load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


pc = _load(ROOT / "deploy" / "docker" / "perf_capture.py", "perf_capture_t1661")
ON = {"PERF_CAPTURE_ENABLED": "1", "PERF_PROBE_EVERY_MINUTES": "30", "PERF_PROBE_KEEP": "48"}
T0 = datetime(2026, 10, 26, 4, 0, tzinfo=timezone.utc).timestamp()   # Mon 26 Oct 09:30 IST
H = 3600.0

BOARD = """# Board

<!-- status:start -->
<!-- status:end -->

## Tickets

| ID | Task | Owner | Status | Scope / acceptance |
|---|---|---|---|---|
| T-001 | First | Claude | TODO | Plain. |
"""


@pytest.fixture()
def repo(tmp_path: Path) -> Path:
    """A fixture checkout: docs/BOARD.md imported into its own .collaboration/tasks.sqlite3 by the real tasks.py."""
    root = tmp_path / "repo"
    (root / "docs").mkdir(parents=True)
    (root / "docs" / "BOARD.md").write_text(BOARD, encoding="utf-8", newline="")
    out = subprocess.run([sys.executable, str(TASKS), "--root", str(root), "import"], capture_output=True, text=True)
    assert out.returncode == 0, out.stdout + out.stderr
    return root


def tasks_in(root: Path):
    """tasks.py of THIS repository, writing the fixture root only (the watchdog passes --root <checkout>)."""
    def run(_root, args):
        assert _root == root
        out = subprocess.run([sys.executable, "-X", "utf8", str(TASKS), "--root", str(root), *args],
                             capture_output=True, text=True, encoding="utf-8")
        return out.returncode, out.stdout + out.stderr
    return run


def items(root: Path) -> list[dict]:
    body = json.loads((root / "docs" / "board.json").read_text(encoding="utf-8"))
    return [e["item"] for e in body["elements"] if "item" in e]


def perf_rows(root: Path) -> list[dict]:
    return [it for it in items(root) if it["title"].removeprefix("P2 · ").startswith("[perf] ")]


def probe(probe_dir: Path, at: str, over: list[dict], error: str | None = None) -> None:
    probe_dir.mkdir(parents=True, exist_ok=True)
    body = {"schema": "mm.perf_probe.v1", "at": at, "results": [], "apiReads": [], "over": over}
    if error:
        body["error"] = error
    (probe_dir / "latest.json").write_text(json.dumps(body), encoding="utf-8")


ATM = {"key": "[perf] read atm-signals", "kind": "read", "name": "atm-signals", "ms": 2400, "budgetMs": 500}


class World:
    def __init__(self, tmp_path: Path, root: Path, conf=None, slow=None):
        self.state_dir = tmp_path / "watchdog"
        self.probe_dir = tmp_path / "perf-probe"
        self.root, self.conf, self.slow = root, dict(ON if conf is None else conf), slow
        self.launched = []

    def step(self, now: float, **kw):
        return pc.perf_step(self.conf, self.state_dir, self.probe_dir, self.root, now, dry_run=kw.get("dry_run", False),
                            paused=kw.get("paused", False), port=4000,
                            launch=lambda root, log: self.launched.append(now) or "started",
                            slow_reader=lambda port: self.slow, tasks=tasks_in(self.root))


# ------------------------------------------------------------------------------------------------- switch, schedule

def test_off_unless_the_switch_is_on(tmp_path, repo):
    w = World(tmp_path, repo, conf={})
    probe(w.probe_dir, "2026-10-26T04:00:00Z", [ATM])
    assert w.step(T0) == {"enabled": False}
    assert w.launched == [] and not w.state_dir.exists() and perf_rows(repo) == []
    assert pc.enabled({"PERF_CAPTURE_ENABLED": "0"}) is False and pc.enabled(ON) is True
    conf = (ROOT / "deploy" / "ops.conf").read_text(encoding="utf-8")
    assert "PERF_CAPTURE_ENABLED=1" in conf and "PERF_PROBE_EVERY_MINUTES=30" in conf and "PERF_PROBE_KEEP=48" in conf


def test_the_probe_starts_every_30_minutes_never_in_a_deploy_or_dry_run(tmp_path, repo):
    w = World(tmp_path, repo)
    assert w.step(T0)["probe"] == "started"
    assert w.step(T0 + 60)["probe"].startswith("next in ")
    assert w.step(T0 + 29 * 60)["probe"].startswith("next in ")
    assert w.step(T0 + 30 * 60)["probe"] == "started"
    assert w.launched == [T0, T0 + 30 * 60]
    assert w.step(T0 + 61 * 60, paused=True)["probe"].startswith("skipped: a deploy")
    assert w.step(T0 + 62 * 60, dry_run=True)["probe"] == "skipped: dry run"
    assert len(w.launched) == 2


def test_watchdog_runs_the_capture_once_per_run_and_tests_never_start_it():
    src = (ROOT / "deploy" / "docker" / "watchdog.py").read_text(encoding="utf-8")
    assert src.count("_perf().perf_step(") == 1
    assert "dry_run=dry_run or data_root != DATA_ROOT" in src
    # T-2063: no probe while the stack rests, Docker does not answer or a deploy runs; 11 Nov 2026: each says why
    call = src.split("_perf().perf_step(", 1)[1].split("port=PUBLISHED", 1)[0]
    assert 'paused=("a deploy is running (maintenance flag)" if paused' in call
    assert 'else "Docker is not answering" if stalled' in call
    assert 'else "the stack is resting for the night" if resting else "")' in call
    # the watchdog never deletes (test_docker_watchdog): the probe trims its own folder (perf-probe.test.cjs)
    assert "unlink(" not in (ROOT / "deploy" / "docker" / "perf_capture.py").read_text(encoding="utf-8")


# ------------------------------------------------------------------------------------------------- auto-ticket

def test_two_probes_in_a_row_make_one_ticket_then_newer_numbers_update_it(tmp_path, repo):
    w = World(tmp_path, repo)
    probe(w.probe_dir, "2026-10-26T04:00:00Z", [ATM])
    assert w.step(T0)["tickets"] == []                          # 1 probe over budget: not yet
    assert perf_rows(repo) == []
    probe(w.probe_dir, "2026-10-26T04:30:00Z", [ATM])
    note = w.step(T0 + 0.5 * H)
    assert note["tickets"] == ["[perf] read atm-signals: created T-002"]
    [row] = perf_rows(repo)
    assert row["title"] == "P2 · [perf] read atm-signals over budget" and row["owner"] == "Claude" and row["status"] == "TODO"
    assert "2400 ms against its budget 500 ms" in row["details"]
    # the same probe file again is not counted twice; a newer probe within 2 h adds nothing
    assert w.step(T0 + 0.6 * H)["tickets"] == []
    probe(w.probe_dir, "2026-10-26T05:00:00Z", [{**ATM, "ms": 2600}])
    assert w.step(T0 + 1 * H)["tickets"] == ["[perf] read atm-signals: T-002 noted recently"]
    probe(w.probe_dir, "2026-10-26T06:30:00Z", [{**ATM, "ms": 3100}])
    assert w.step(T0 + 2.5 * H)["tickets"] == ["[perf] read atm-signals: updated T-002"]
    [row] = perf_rows(repo)                                     # still ONE ticket, with the latest numbers
    assert "Still over budget" in row["details"] and "3100 ms against its budget 500 ms" in row["details"]
    assert [it["id"] for it in items(repo)] == ["T-001", "T-002"]


def test_a_streak_breaks_when_the_key_is_within_budget_and_a_failed_probe_is_skipped(tmp_path, repo):
    w = World(tmp_path, repo)
    probe(w.probe_dir, "2026-10-26T04:00:00Z", [ATM])
    w.step(T0)
    probe(w.probe_dir, "2026-10-26T04:30:00Z", [])
    w.step(T0 + 0.5 * H)
    probe(w.probe_dir, "2026-10-26T05:00:00Z", [], error="http://127.0.0.1:4000 did not answer within 20 s")
    w.step(T0 + 1 * H)
    probe(w.probe_dir, "2026-10-26T05:30:00Z", [ATM])
    assert w.step(T0 + 1.5 * H)["tickets"] == []
    assert perf_rows(repo) == []


def test_recovered_for_24_h_adds_one_note_and_never_closes(tmp_path, repo):
    w = World(tmp_path, repo)
    for i, at in enumerate(("2026-10-26T04:00:00Z", "2026-10-26T04:30:00Z")):
        probe(w.probe_dir, at, [ATM])
        w.step(T0 + i * 0.5 * H)
    probe(w.probe_dir, "2026-10-26T12:00:00Z", [])
    assert w.step(T0 + 8 * H)["tickets"] == []                 # within budget, but not for 24 h yet
    assert w.step(T0 + 30 * H)["tickets"] == []                # 24 h passed, but no probe measured it since
    probe(w.probe_dir, "2026-10-27T06:00:00Z", [])
    assert w.step(T0 + 30.1 * H)["tickets"] == ["recovered T-002"]
    probe(w.probe_dir, "2026-10-27T06:30:00Z", [])
    assert w.step(T0 + 31 * H)["tickets"] == []                # once
    [row] = perf_rows(repo)
    assert row["status"] == "TODO" and row["details"].count("Recovered: within budget for 24 h") == 1


def test_a_ticket_the_lead_closed_is_not_reused(tmp_path, repo):
    w = World(tmp_path, repo)
    for i, at in enumerate(("2026-10-26T04:00:00Z", "2026-10-26T04:30:00Z")):
        probe(w.probe_dir, at, [ATM])
        w.step(T0 + i * 0.5 * H)
    code, out = tasks_in(repo)(repo, ["update", "T-002", "--status", "DONE"])
    assert code == 0, out
    probe(w.probe_dir, "2026-10-26T05:00:00Z", [ATM])
    assert w.step(T0 + 3 * H)["tickets"] == ["[perf] read atm-signals: created T-003"]   # a new regression, a new row
    assert [it["id"] for it in perf_rows(repo)] == ["T-002", "T-003"]


def test_part_a_route_over_budget_for_15_min_makes_the_same_kind_of_ticket_api_rows_included(tmp_path, repo):
    since = datetime.fromtimestamp(T0 - 20 * 60, timezone.utc).isoformat()
    recent = datetime.fromtimestamp(T0 - 5 * 60, timezone.utc).isoformat()
    slow = {"items": [
        {"kind": "api", "service": "market-data", "route": "/api/market/option-chain/{symbol}", "p95_ms": 1900,
         "budget_ms": 500, "over_since": since},
        {"kind": "read", "name": "inbox", "ms": 900, "budget_ms": 500, "over_since": recent},      # only 5 min
        {"kind": "page", "name": "/option-chain", "ms": 6000, "budget_ms": 3000, "over_s": 1800},
    ]}
    w = World(tmp_path, repo, slow=slow)
    note = w.step(T0)
    assert sorted(note["tickets"]) == ["[perf] /option-chain settled: created T-003",
                                       "[perf] api market-data /api/market/option-chain/{symbol}: created T-002"]
    titles = sorted(r["title"] for r in perf_rows(repo))
    assert titles == ["P2 · [perf] /option-chain settled over budget",
                      "P2 · [perf] api market-data /api/market/option-chain/{symbol} over budget"]
    api = next(r for r in perf_rows(repo) if "api market-data" in r["title"])
    assert "API read market-data /api/market/option-chain/{symbol} 1900 ms against its budget 500 ms" in api["details"]
    # read at most every 5 minutes; a route that is not built yet (None) changes nothing
    w.slow = None
    assert w.step(T0 + 60)["tickets"] == [] and len(perf_rows(repo)) == 2
    assert pc.slow_rows({"rows": [{"kind": "read", "name": "x", "over_s": 60}]}, T0) == []
    assert pc.slow_rows([{"kind": "read", "name": "x", "over_s": 900}], T0)[0]["key"] == "[perf] read x"


def test_t4147_a_key_over_budget_for_the_day_is_not_recovered(tmp_path, repo):
    """19 Nov triage: 'Recovered: within budget for 24 h' was noted while the day's p95 (System > Slow pages) was over
    budget: the recovery clock followed the probe and the 15-minute rule only. Part A's rows over budget in the recent
    window or over the day now restart it."""
    w = World(tmp_path, repo)
    for i, at in enumerate(("2026-10-26T04:00:00Z", "2026-10-26T04:30:00Z")):
        probe(w.probe_dir, at, [ATM])
        w.step(T0 + i * 0.5 * H)
    day_over = {"items": [{"kind": "read", "name": "atm-signals", "p95_ms": 700, "budget_ms": 500,
                           "over_recent": False, "over_day": True, "incident": False, "over_s": 0}]}
    w.slow = day_over
    probe(w.probe_dir, "2026-10-27T05:30:00Z", [])
    assert w.step(T0 + 29 * H)["tickets"] == []                     # no 15-minute incident: no new note either
    probe(w.probe_dir, "2026-10-27T06:00:00Z", [])
    w.slow = None
    assert w.step(T0 + 30.1 * H)["tickets"] == [], "old: recovered, with the day still over budget"
    probe(w.probe_dir, "2026-10-28T10:00:00Z", [])
    assert w.step(T0 + 55 * H)["tickets"] == ["recovered T-002"]    # a whole day later with nothing over
    assert pc.over_day_keys({"items": [{"kind": "api", "service": "market-data", "route": "/api/x", "over_day": True},
                                       {"kind": "page", "name": "/ideas", "over_recent": True},
                                       {"kind": "read", "name": "inbox"}]}) == {"[perf] api market-data /api/x",
                                                                                "[perf] /ideas settled"}


def test_open_ticket_matches_the_key_exactly_not_a_longer_key(tmp_path, repo):
    code, out = tasks_in(repo)(repo, ["add", "--owner", "Claude", "--title", "[perf] read atm-signals-extra over budget"])
    assert code == 0, out
    assert pc.open_ticket(repo, "[perf] read atm-signals") is None
    assert pc.open_ticket(repo, "[perf] read atm-signals-extra") == "T-002"


def test_a_reprioritised_ticket_is_still_found_by_its_key(tmp_path):
    # T-2359: perf tickets start at P2 and the lead may move them to P1; the key still finds the one open ticket
    import importlib.util
    spec = importlib.util.spec_from_file_location("t2359_board_tickets", Path(__file__).resolve().parents[2] / "scripts" / "board_tickets.py")
    board_tickets = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(board_tickets)
    (tmp_path / "docs").mkdir()
    rows = [{"item": {"id": "T-9", "title": "P1 · [perf] read inbox over budget", "status": "TODO"}},
            {"item": {"id": "T-8", "title": "P2 · [perf] read news over budget", "status": "DONE"}}]
    (tmp_path / "docs" / "board.json").write_text(json.dumps({"schema": 2, "elements": rows}), encoding="utf-8")
    assert board_tickets.open_ticket(tmp_path, "[perf] read inbox") == "T-9"
    assert board_tickets.open_ticket(tmp_path, "[perf] read news") is None

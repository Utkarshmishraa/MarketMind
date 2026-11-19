"""T-3743 (owner 7 Nov "make everything automatic"): a perf ticket the host watchdog filed closes by itself after
PERF_AUTOCLOSE_SESSIONS (5) session days in a row within budget, each measured at least PERF_AUTOCLOSE_MIN_PROBES (3) times
inside the session (the one session owner decides what "in session" is: here a fake reader), never on a day the key was
over budget, never on days before its last over-budget reading. The board is the fixture repo of test_t1661_perf_capture
(the real scripts/tasks.py; the real board is never touched). Fails on the old capture: it only wrote a "recovered" note."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from test_t1661_perf_capture import ATM, ON, T0, World, items, pc, perf_rows, probe, repo  # noqa: F401 (repo: fixture)

pytestmark = pytest.mark.usefixtures("git_sandbox")
IST = timezone(timedelta(hours=5, minutes=30))
DAY0 = datetime(2026, 10, 26, 0, 0, tzinfo=IST)


def in_session(moment: datetime) -> bool:
    """A fake of the one session reader: 09:15-15:30 IST."""
    local = moment.astimezone(IST)
    return (9, 15) <= (local.hour, local.minute) < (15, 30)


def at(day: int, hour: float) -> float:
    return (DAY0 + timedelta(days=day, hours=hour)).timestamp()


def stamp(moment: float) -> str:
    return datetime.fromtimestamp(moment, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class Run:
    """One watchdog run per call, a probe taken at that moment; the fixture board is real."""

    def __init__(self, tmp_path, root, **conf):
        self.w = World(tmp_path, root, conf={**ON, **conf})

    def probe(self, moment: float, over=(), results=True, session=True):
        body = {"schema": "mm.perf_probe.v1", "at": stamp(moment), "results": [{"page": "/x"}] if results else [],
                "apiReads": [], "over": list(over)}
        self.w.probe_dir.mkdir(parents=True, exist_ok=True)
        import json
        (self.w.probe_dir / "latest.json").write_text(json.dumps(body), encoding="utf-8")
        from test_t1661_perf_capture import tasks_in
        return pc.perf_step(self.w.conf, self.w.state_dir, self.w.probe_dir, self.w.root, moment, dry_run=False, paused=False,
                            port=4000, launch=lambda root, log: "started", slow_reader=lambda port: None,
                            tasks=tasks_in(self.w.root), in_session=in_session if session else (lambda m: False))

    def clean_day(self, day: int, probes: int = 3, over_on: int | None = None):
        out = []
        for n in range(probes):
            over = [ATM] if over_on == n else []
            out += self.probe(at(day, 10 + n * 0.5), over=over)["tickets"]
        return [line for line in out if line.startswith("closed")]   # the 24 h "recovered" note is the old behaviour


def ticket(run: Run):
    """Day 0: two probes over budget in a row in the session: the ticket is filed."""
    run.probe(at(0, 10))
    run.probe(at(0, 10.5), over=[ATM])
    note = run.probe(at(0, 11), over=[ATM])
    assert any("created" in line for line in note["tickets"]), note
    [row] = perf_rows(run.w.root)
    return row["id"]


def status(run: Run, tid: str) -> str:
    return next(it["status"] for it in items(run.w.root) if it["id"] == tid)


def test_five_clean_session_days_close_the_ticket_with_the_days_named(tmp_path, repo):
    run = Run(tmp_path, repo)
    tid = ticket(run)
    for day in (1, 2, 3, 4):
        assert run.clean_day(day) == []
        assert status(run, tid) == "TODO"                       # four clean days are not enough
    assert run.clean_day(5)[-1] == f"closed {tid}"
    row = next(it for it in items(repo) if it["id"] == tid)
    assert row["status"].startswith("DONE")
    assert "each of the last 5 session days (2026-10-27, 2026-10-28, 2026-10-29, 2026-10-30, 2026-10-31" in row["details"]
    assert "at least 3 probes each" in row["details"]


def test_a_day_over_budget_in_the_session_restarts_the_count(tmp_path, repo):
    run = Run(tmp_path, repo)
    tid = ticket(run)
    for day in (1, 2):
        run.clean_day(day)
    run.clean_day(3, over_on=1)                                  # over budget once on day 3
    for day in (4, 5, 6, 7):
        assert run.clean_day(day) == []
    assert status(run, tid) == "TODO"                            # four clean days since: still open
    assert run.clean_day(8)[-1] == f"closed {tid}"               # the fifth clean day after it


def test_a_thinly_measured_day_is_not_a_clean_day(tmp_path, repo):
    run = Run(tmp_path, repo)
    tid = ticket(run)
    for day in (1, 2, 3, 4):
        run.clean_day(day)
    assert run.clean_day(5, probes=2) == []                      # two probes: the day does not count
    assert status(run, tid) == "TODO"
    assert run.clean_day(6)[-1] == f"closed {tid}"               # days 2-6 are the newest five counted days


def test_probes_outside_the_session_count_for_nothing(tmp_path, repo):
    run = Run(tmp_path, repo)
    tid = ticket(run)
    for day in range(1, 8):
        for n in range(3):
            assert [x for x in run.probe(at(day, 19 + n * 0.5), session=False)["tickets"] if x.startswith("closed")] == []
    assert status(run, tid) == "TODO"


def test_a_probe_that_measured_nothing_proves_nothing(tmp_path, repo):
    run = Run(tmp_path, repo)
    tid = ticket(run)
    for day in range(1, 8):
        for n in range(3):
            run.probe(at(day, 10 + n * 0.5), results=False)
    assert status(run, tid) == "TODO"


def test_the_close_can_be_switched_off_and_no_session_reader_means_no_close(tmp_path, repo):
    off = Run(tmp_path / "off", repo, PERF_AUTOCLOSE_SESSIONS="0")
    tid = ticket(off)
    for day in range(1, 8):
        off.clean_day(day)
    assert status(off, tid) == "TODO"
    # the old call (no in_session): nothing is counted, nothing closes
    world = World(tmp_path / "old", repo)
    for day in range(1, 8):
        for n in range(3):
            probe(world.probe_dir, stamp(at(day, 10 + n * 0.5)), [])
            assert world.step(at(day, 10 + n * 0.5))["tickets"] == []


def test_a_ticket_the_lead_closed_meanwhile_is_only_forgotten(tmp_path, repo):
    from test_t1661_perf_capture import tasks_in
    run = Run(tmp_path, repo)
    tid = ticket(run)
    for day in (1, 2, 3, 4):
        run.clean_day(day)
    code, out = tasks_in(repo)(repo, ["update", tid, "--status", "DONE"])
    assert code == 0, out
    assert run.clean_day(5) == []                                # nothing to close, no second DONE note
    assert [it["id"] for it in perf_rows(repo)] == [tid]


def test_the_watchdog_hands_the_one_session_reader_to_the_capture():
    from test_t1661_perf_capture import ROOT
    src = (ROOT / "deploy" / "docker" / "watchdog.py").read_text(encoding="utf-8")
    call = src.split("_perf().perf_step(", 1)[1].split("except Exception", 1)[0]
    assert 'freeze_now(moment, conf)["held"]' in call and "in_session=" in call
    conf = (ROOT / "deploy" / "ops.conf").read_text(encoding="utf-8")
    assert "PERF_AUTOCLOSE_SESSIONS=5" in conf and "PERF_AUTOCLOSE_MIN_PROBES=3" in conf

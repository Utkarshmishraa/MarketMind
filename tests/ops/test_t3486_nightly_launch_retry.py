"""T-3486 (review 13 Nov 2026): the watchdog's nightly_step wrote the nightly row (started: True) and marked the session
BEFORE launch(NIGHTLY), so a launch that raised read as started and was never tried again.

Now the row follows a successful launch; a failed launch writes a nightly_failed row, an incident and is tried again
NIGHTLY_RETRY_S later, at most NIGHTLY_LAUNCH_ATTEMPTS times per session (then one nightly_gave_up row). Fixed clocks,
a fake launcher, temp folders: no process is started."""
from __future__ import annotations

import importlib.util
import json
from datetime import date, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


rc = _load("rest_cycle_t3486", ROOT / "deploy" / "docker" / "rest_cycle.py")
CONF = rc.POLICY.load_conf()
SCHEDULE = rc.POLICY.session_reader(CONF)
IST = rc.POLICY.session_module().IST
THU = date(2026, 10, 15)


def latest() -> datetime:
    return rc.rest_latest(datetime(THU.year, THU.month, THU.day, 20, 0, tzinfo=IST), CONF, SCHEDULE)


def rows(tmp_path: Path) -> list[dict]:
    log = tmp_path / rc.REST_LOG
    return [json.loads(x) for x in log.read_text(encoding="utf-8").splitlines()] if log.exists() else []


class Launcher:
    """Raises for the first ``fail`` launches, then records the argv."""

    def __init__(self, fail: int):
        self.fail, self.calls, self.started = fail, 0, []

    def __call__(self, argv):
        self.calls += 1
        if self.calls <= self.fail:
            raise OSError("SIMULATED: powershell.exe could not be started")
        self.started.append(argv)


def step(when: datetime, state: dict, tmp_path: Path, launch) -> tuple[dict, dict]:
    new: dict = {}
    out = rc.nightly_step(state, new, CONF, when.timestamp(), dry_run=False, schedule=SCHEDULE, launch=launch,
                          state_dir=tmp_path)
    return out, new


def test_a_launch_that_raises_once_is_logged_as_failed_and_started_on_a_later_run(tmp_path):
    t0 = latest() - timedelta(minutes=20)
    launch, state = Launcher(fail=1), {}
    out, state = step(t0, state, tmp_path, launch)
    assert launch.calls == 1 and launch.started == []
    assert out["incident"]["action"] == "report" and "did not start" in out["incident"]["reason"]
    assert [r["event"] for r in rows(tmp_path)] == ["nightly_failed"]   # old: a "nightly" started row, never retried
    assert not any(r.get("started") for r in rows(tmp_path))
    out, state = step(t0 + timedelta(minutes=2), state, tmp_path, launch)   # inside the retry wait: nothing
    assert out["action"] == "none" and launch.calls == 1
    out, state = step(t0 + timedelta(seconds=rc.NIGHTLY_RETRY_S + 1), state, tmp_path, launch)
    assert out["result"] == "nightly full suite started" and launch.started == [rc.NIGHTLY]
    last = rows(tmp_path)[-1]
    assert last["event"] == "nightly" and last["started"] is True and last["attempt"] == 2
    out, state = step(t0 + timedelta(seconds=rc.NIGHTLY_RETRY_S + 120), state, tmp_path, launch)
    assert out["action"] == "none" and launch.calls == 2                   # started once: never again


def test_the_retry_is_bounded_then_one_gave_up_row(tmp_path):
    t0 = latest() - timedelta(minutes=25)
    launch, state = Launcher(fail=99), {}
    for n in range(rc.NIGHTLY_LAUNCH_ATTEMPTS + 2):
        _, state = step(t0 + timedelta(seconds=n * (rc.NIGHTLY_RETRY_S + 1)), state, tmp_path, launch)
    assert launch.calls == rc.NIGHTLY_LAUNCH_ATTEMPTS and launch.started == []
    events = [r["event"] for r in rows(tmp_path)]
    assert events == ["nightly_failed"] * (rc.NIGHTLY_LAUNCH_ATTEMPTS - 1) + ["nightly_gave_up"]


def test_the_watchdog_writes_the_failed_launch_as_an_incident():
    text = (ROOT / "deploy" / "docker" / "watchdog.py").read_text(encoding="utf-8")
    assert 'if nightly_note.get("incident"):' in text and 'rest_incidents.append(nightly_note["incident"])' in text

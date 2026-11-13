"""T-3538 (review 14 Nov 2026): the watchdog wrote ``rest.collector_rested_session`` BEFORE it launched the collector's
stop (feed-down), and shared.collector_state trusted it, so the collector's readers skipped a collector that was still
up, or whose stop failed. That record is now the rest REQUESTED; the watchdog's next pass records
``collector_rest_confirmed`` only from the launch's own rest-log row with docker_down_exit 0, and the readers wait for
it (core/ideas/tests/test_t3475_collector_rest.py). Fixed clock (Fri 16 Oct 2026), a temporary watchdog folder; no
Docker, no launch."""
from __future__ import annotations

import importlib.util
from datetime import date, datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("rest_cycle_t3538", ROOT / "deploy" / "docker" / "rest_cycle.py")
rc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rc)
CONF = rc.POLICY.load_conf()
SCHEDULE = rc.POLICY.session_reader(CONF)
IST = rc.POLICY.session_module().IST
FRI = date(2026, 10, 16)


def at(hh: int, mm: int = 0) -> datetime:
    return datetime(FRI.year, FRI.month, FRI.day, hh, mm, tzinfo=IST).astimezone(timezone.utc)


def requested(launched: datetime) -> dict:
    return {"rest": {"collector_rested_session": "2026-10-16", "collector_launched_at": launched.isoformat(),
                     "collector_attempts": {"session": "2026-10-16", "n": 1}}}


def outcome(tmp_path: Path, when: datetime, code) -> None:
    rc.log_row(tmp_path, {"at": when.isoformat(), "event": "collector_rest", "session": "2026-10-16",
                          "docker_down_exit": code})


def step(tmp_path, state, when):
    new, launched = {}, []

    def docker(*args, timeout=60):   # never reached: the rest of this session was already requested
        raise AssertionError(f"docker read {args}")
    rc.collector_rest_step(state, new, CONF, when.timestamp(), dry_run=False, maintenance=False, freeze_held=False,
                           schedule=SCHEDULE, docker=docker, launch=launched.append, state_dir=tmp_path, jobs=("x",))
    assert launched == []
    return new


def test_a_requested_rest_is_not_confirmed_until_its_stop_succeeded(tmp_path):
    state = requested(at(16, 25))
    new = step(tmp_path, state, at(16, 26))                         # the stop still runs: no outcome row yet
    assert new["rest"]["collector_rested_session"] == "2026-10-16"  # the request stays (a launch is never repeated)
    assert "collector_rest_confirmed" not in new["rest"]
    outcome(tmp_path, at(16, 27), 0)                                # feed-down exit 0
    new = step(tmp_path, new, at(16, 28))
    assert new["rest"]["collector_rest_confirmed"] == "2026-10-16"  # old code: no confirmation existed
    assert new["rest"]["collector_rest_confirmed_at"] == at(16, 27).isoformat()


def test_a_failed_stop_is_never_confirmed(tmp_path):
    state = requested(at(16, 25))
    outcome(tmp_path, at(16, 26), 1)                                # feed-down failed
    new = step(tmp_path, state, at(16, 27))                         # inside the 5-min retry wait: request kept
    assert new["rest"].get("collector_rested_session") == "2026-10-16"
    assert "collector_rest_confirmed" not in new["rest"]


def test_an_older_launchs_success_does_not_confirm_a_later_request(tmp_path):
    outcome(tmp_path, at(16, 0), 0)                                 # a row from before this launch
    new = step(tmp_path, requested(at(16, 25)), at(16, 26))
    assert "collector_rest_confirmed" not in new["rest"]


def test_a_dry_run_confirms_nothing(tmp_path):
    rest = requested(at(16, 25))["rest"]
    outcome(tmp_path, at(16, 26), 0)
    assert rc.confirm_collector_rest(rest, state_dir=tmp_path, dry_run=True) == ""
    assert rc.confirm_collector_rest(rest, state_dir=tmp_path, dry_run=False) == "2026-10-16"
    assert rest["collector_rest_confirmed"] == "2026-10-16"
    assert rc.confirm_collector_rest(rest, state_dir=tmp_path, dry_run=False) == ""   # once

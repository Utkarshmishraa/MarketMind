"""Owner 10 Dec 2026: a silent Docker engine is restarted by the watchdog and the owner is told."""
import importlib.util
from datetime import datetime, timezone
from pathlib import Path

_PATH = Path(__file__).resolve().parents[2] / "deploy" / "docker" / "rest_cycle.py"
_spec = importlib.util.spec_from_file_location("rest_cycle_engine", _PATH)
REST = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(REST)

T0 = datetime(2026, 12, 10, 5, 30, tzinfo=timezone.utc).timestamp()   # 11:00 IST


def _run(tmp_path, state, at, *, silent=True, resting=False, busy="", compacting=False):
    new, launched = dict(state), []
    note = REST.engine_recover_step(state, new, T0 + at, silent=silent, resting=resting, busy=busy,
                                    launch=launched.append, state_dir=tmp_path, mutex=lambda _n: compacting)
    return new, note, launched


def test_restarts_only_after_the_silent_limit_and_tells_the_owner(tmp_path):
    state, note, launched = _run(tmp_path, {}, 0)
    assert note["action"] == "none" and launched == []
    state, note, launched = _run(tmp_path, state, REST.ENGINE_SILENT_RESTART_S)
    assert note["action"] == "restart"
    assert launched[0] == REST.engine_restart_argv() and "11:00" in launched[1][-1]
    _, note, launched = _run(tmp_path, state, REST.ENGINE_SILENT_RESTART_S + 60)
    assert note["action"] == "none" and launched == []        # its own restart is not interrupted


def test_never_while_resting_deploying_or_compacting(tmp_path):
    for held in ({"resting": True}, {"busy": "a deploy is running"}, {"compacting": True}):
        state, _, _ = _run(tmp_path, {}, 0, **held)
        _, note, launched = _run(tmp_path, state, 3600, **held)
        assert note["action"] == "none" and launched == [], held


def test_gives_up_after_the_allowed_restarts(tmp_path):
    state, seen = {}, []
    for minute in range(0, 120):
        state, note, _ = _run(tmp_path, state, minute * 60)
        if note["action"] != "none":
            seen.append(note["action"])
    assert seen == ["restart"] * REST.ENGINE_RESTART_MAX + ["gave-up"]


def test_the_app_alert_lasts_an_hour_after_recovery(tmp_path):
    state, _, _ = _run(tmp_path, {}, 0)
    state, _, _ = _run(tmp_path, state, REST.ENGINE_SILENT_RESTART_S)
    state, note, _ = _run(tmp_path, state, 600, silent=False)
    assert note["alert"]["stage"] == "restarted" and "11:00 and 11:10" in note["alert"]["reason"]
    _, note, _ = _run(tmp_path, state, 600 + REST.ENGINE_NOTE_S, silent=False)
    assert "alert" not in note


def test_a_self_recovery_raises_nothing(tmp_path):
    state, _, _ = _run(tmp_path, {}, 0)
    _, note, _ = _run(tmp_path, state, 60, silent=False)
    assert "alert" not in note


def test_restart_kills_the_frozen_engine_then_starts_the_stack(tmp_path):
    ran = []

    class Fake:
        def run(self, argv, timeout=0):
            ran.append(argv)
            return 0, ""

        def sleep(self, _s):
            pass

        def now(self):
            return datetime.fromtimestamp(T0, timezone.utc)

    assert REST.restart_engine(Fake(), state_dir=tmp_path) == 0
    assert ["wsl.exe", "--shutdown"] in ran and ran[-1] == REST.START_ARGV
    assert ran.index(["wsl.exe", "--shutdown"]) > max(i for i, a in enumerate(ran) if a[0] == "taskkill.exe")

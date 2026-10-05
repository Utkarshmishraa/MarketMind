"""`marketmind engine mode`: the override file, the freeze refusal, the typed word and observe-wins resolution."""
from __future__ import annotations

import base64
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(SCRIPTS.parent / "mia"))
import engine_mode  # noqa: E402
import mm_policy  # noqa: E402
import signal_mode  # noqa: E402

IST = timezone(timedelta(hours=5, minutes=30))
FROZEN_NOW = datetime(2026, 10, 6, 10, 0, tzinfo=IST)     # Tuesday inside 08:30-15:45
EVENING = datetime(2026, 10, 6, 17, 0, tzinfo=IST)        # release window


def b64(text: str) -> str:
    return base64.b64encode(text.encode()).decode()


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(mm_policy, "INCIDENT_DIR", tmp_path / "incidents")
    monkeypatch.setenv("MIA_SIGNAL_ENGINE_OVERRIDE", str(tmp_path / "override.yaml"))
    restarts = []
    return {"file": tmp_path / "override.yaml", "restarts": restarts, "inc": tmp_path / "incidents",
            "restart": lambda: restarts.append(1) or "restarted"}


def run(env, mode, now=EVENING, **kw):
    out = []
    code = engine_mode.set_mode(mode, path=env["file"], now=now, restart=env["restart"], print_fn=out.append, **kw)
    return code, "\n".join(out)


def test_submit_needs_the_typed_word_and_shows_the_replay_warning(env):
    code, out = run(env, "submit")
    assert code == 2 and "28 signals a day" in out and "SUBMIT" in out
    assert not env["file"].exists() and not env["restarts"]


def test_submit_preview_changes_nothing(env):
    code, out = run(env, "submit", dry_run=True)
    assert code == 0 and "28 signals a day" in out and not env["file"].exists()


def test_submit_with_the_word_writes_the_override_outside_git_and_restarts_only_the_collector(env):
    code, out = run(env, "submit", confirm="SUBMIT")
    assert code == 0 and "SIGNAL ENGINE MODE: SUBMIT" in out
    assert signal_mode.read_override(env["file"]) == ("submit", None)
    assert env["restarts"] == [1]
    assert env["file"].stat().st_mode & 0o777 in (0o644, 0o666)   # 0o666 only on a Windows filesystem
    assert "/mia/config" not in str(env["file"]).replace("\\", "/")


def test_wrong_word_is_refused(env):
    for word in ("submit", "Submit", "yes", ""):
        assert run(env, "submit", confirm=word)[0] == 2
    assert not env["file"].exists()


def test_observe_is_written_and_wins_over_a_submit_repo_yaml(env):
    run(env, "submit", confirm="SUBMIT")
    code, _ = run(env, "observe")
    assert code == 0 and signal_mode.resolve_mode("submit", env["file"]) == "observe"


def test_unchanged_mode_does_nothing(env):
    run(env, "observe")
    env["restarts"].clear()
    code, out = run(env, "observe")
    assert code == 0 and "Already OBSERVE" in out and not env["restarts"]


def test_damaged_override_is_observe_and_reported(env):
    env["file"].write_text("gateway: [", encoding="utf-8")
    e = engine_mode.effective(env["file"])
    assert e["effective"] == "observe" and e["override_error"]
    assert any("INVALID" in line for line in engine_mode.status_lines(env["file"]))


def test_freeze_refuses_without_a_reason(env):
    code, out = run(env, "observe", now=FROZEN_NOW)
    assert code == 3 and "CHANGE FREEZE" in out and not env["file"].exists() and not env["restarts"]


def test_freeze_short_reason_refused(env):
    code, out = run(env, "observe", now=FROZEN_NOW, force_reason_b64=b64("short"))
    assert code == 4 and not env["file"].exists()


def test_freeze_forced_with_a_typed_reason_is_logged_as_an_incident(env):
    code, _ = run(env, "observe", now=FROZEN_NOW, force_reason_b64=b64("collector config is wrong, rolling back"))
    assert code == 0 and signal_mode.read_override(env["file"])[0] == "observe"
    assert len(list(env["inc"].glob("*freeze-force*"))) == 1


def test_status_never_needs_root_or_changes_anything(env, capsys):
    assert engine_mode.main(["status", "--file", str(env["file"])]) == 0
    assert "Signal engine mode on this machine" in capsys.readouterr().out and not env["file"].exists()

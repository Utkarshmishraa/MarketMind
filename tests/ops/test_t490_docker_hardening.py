"""T-490: Docker-runtime hardening. The server gets the machine role (its Kite-login check fails closed without it), the
host watchdog never writes raw container logs, and its scheduled task survives a live laptop on battery.
Fixture values only; no Docker or Kite call is made."""
import importlib.util
from pathlib import Path
from types import SimpleNamespace

import yaml

ROOT = Path(__file__).resolve().parents[2]
COMPOSE = ROOT / "deploy" / "docker" / "compose.yaml"
spec = importlib.util.spec_from_file_location("docker_watchdog_t490", ROOT / "deploy" / "docker" / "watchdog.py")
wd = importlib.util.module_from_spec(spec)
spec.loader.exec_module(wd)

FAKE = "fixturetokenvalue1234567890"
RAW_LOG = (f"INFO request headers authorization: Bearer {FAKE}\n"
           f"ERROR kite call failed access_token={FAKE}&x=1\n"
           f"DEBUG env ZERODHA_ACCESS_TOKEN={FAKE}\n"
           "Thread 0x01 (most recent call first): File engine.py line 10\n")


def test_server_receives_the_host_resolved_machine_role():
    services = yaml.safe_load(COMPOSE.read_text(encoding="utf-8"))["services"]
    assert services["broker"]["environment"]["MARKETMIND_ROLE"] == "${MARKETMIND_ROLE:-}"
    assert services["web"]["environment"]["MARKETMIND_ROLE"] == "${MARKETMIND_ROLE:-}"
    # T-2514: decisions reads it too (header.readiness: a dev PC's missing Kite login is information, not a fix)
    assert services["ideas"]["environment"]["MARKETMIND_ROLE"] == "${MARKETMIND_ROLE:-}"


def test_diagnostics_log_is_redacted_before_it_is_written(monkeypatch, tmp_path):
    def fake_docker(*args, timeout=30):
        return SimpleNamespace(returncode=0, stdout=RAW_LOG if args[0] == "logs" else "", stderr="")

    monkeypatch.setattr(wd, "_docker", fake_docker)
    monkeypatch.setattr(wd.time, "sleep", lambda s: None)
    path = wd.diagnose("marketmind-local-ideas-1", tmp_path / "diagnostics", "20261017T000000Z")
    text = path.read_text(encoding="utf-8")
    assert FAKE not in text
    assert "[REDACTED]" in text and "most recent call first" in text   # the hang evidence itself is kept


def test_restart_error_in_the_incident_row_is_redacted():
    assert FAKE not in wd.redact(f"Error: token={FAKE}")


def test_capture_is_withheld_when_the_shared_redaction_cannot_load(monkeypatch, tmp_path):
    assert wd._load_redactor(tmp_path / "missing-redact.py") is None
    monkeypatch.setattr(wd, "_load_redactor", lambda path=None: None)
    monkeypatch.setattr(wd, "_REDACTOR", [])   # T-1532: the redactor is loaded once per process
    assert wd.redact(RAW_LOG) == wd.WITHHELD


def test_watchdog_task_runs_on_battery():
    text = (ROOT / "deploy" / "docker" / "Install-DockerWatchdog.ps1").read_text(encoding="utf-8")
    settings = text[text.index("New-ScheduledTaskSettingsSet"):text.index("if ($PSCmdlet.ShouldProcess($name, \"Register")]
    assert "-AllowStartIfOnBatteries" in settings and "-DontStopIfGoingOnBatteries" in settings

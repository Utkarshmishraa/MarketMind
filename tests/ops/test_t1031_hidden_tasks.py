"""T-1031 (owner 18 Oct): a console window flashed on the desktop every 2 minutes. The 'MarketMind Docker watchdog'
scheduled task ran python.exe (a console program) in the interactive session and its docker.exe children opened their
own consoles. The watchdog now runs windowless and the nightly snapshot PowerShell starts hidden."""
from pathlib import Path

DOCKER = Path(__file__).resolve().parents[2] / "deploy" / "docker"


def test_the_watchdog_task_runs_pythonw_hidden():
    text = (DOCKER / "Install-DockerWatchdog.ps1").read_text(encoding="utf-8")
    assert "pythonw.exe" in text
    assert text.index("pythonw.exe") < text.index("'.venv-win\Scripts\python.exe'")   # windowless first, console only as fallback
    assert "-Hidden" in text


def test_the_watchdog_starts_docker_without_a_window():
    text = (DOCKER / "watchdog.py").read_text(encoding="utf-8")
    assert 'creationflags=flags' in text and 'CREATE_NO_WINDOW' in text


def test_the_nightly_snapshot_powershell_starts_hidden():
    text = (DOCKER / "Install-NightlySnapshot.ps1").read_text(encoding="utf-8")
    assert text.count("-WindowStyle Hidden") == 2 and "-Hidden" in text

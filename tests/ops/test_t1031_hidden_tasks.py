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


def test_every_child_the_host_scripts_start_is_windowless():
    """T-1691 (owner 24 Oct, RECURRING after T-1031): the watchdog's wsl.exe calls had no CREATE_NO_WINDOW, so a console
    flashed every minute. Every subprocess call in the host scripts passes creationflags (hidden_run, or DETACHED)."""
    import ast
    bare = []
    for name in ("watchdog.py", "perf_capture.py"):
        tree = ast.parse((DOCKER / name).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in ("run", "Popen")
                    and isinstance(node.func.value, ast.Name) and node.func.value.id == "subprocess"
                    and not any(k.arg == "creationflags" for k in node.keywords)):
                bare.append(f"{name}:{node.lineno}")
    assert not bare, bare


def test_the_watchdog_runs_wsl_through_the_hidden_helper(monkeypatch):
    import importlib.util
    import subprocess
    spec = importlib.util.spec_from_file_location("mm_watchdog_t1691", DOCKER / "watchdog.py")
    wd = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(wd)
    seen = []
    monkeypatch.setattr(subprocess, "run", lambda argv, **kw: seen.append((argv[0], kw.get("creationflags"))) or
                        subprocess.CompletedProcess(argv, 0, b"", b""))
    wd.wsl_running()
    wd.wsl_script("heavy-run.sh", "--status", keep_cache=True)
    assert [a for a, _ in seen] == ["wsl.exe", "wsl.exe"]
    assert all(f == wd.NO_WINDOW for _, f in seen)


def test_the_nightly_snapshot_powershell_starts_hidden():
    text = (DOCKER / "Install-NightlySnapshot.ps1").read_text(encoding="utf-8")
    assert text.count("-WindowStyle Hidden") == 2 and "-Hidden" in text


def test_the_hourly_disk_compaction_retry_starts_with_no_window():
    # owner 16 Nov 2026: "a powershell terminal keeps popping up": the task that retries every hour opened a window
    text = (DOCKER / "Install-CompactDisks.ps1").read_text(encoding="utf-8")
    assert "-Execute 'conhost.exe'" in text and "--headless powershell.exe" in text
    assert "-WindowStyle Hidden" in text and "-Hidden" in text
    assert "-Execute 'powershell.exe'" not in text

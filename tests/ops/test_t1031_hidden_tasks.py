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
    flashed every minute. Every subprocess call in the host scripts passes creationflags (hidden_run, NO_WINDOW)."""
    import ast
    bare = []
    for name in ("watchdog.py", "perf_capture.py", "rest_cycle.py"):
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


# ── owner, 16 Nov 2026: "one WSL, one PowerShell and one Ollama terminal keep popping up every now and then" ──────────
def _load(name: str):
    import importlib.util
    spec = importlib.util.spec_from_file_location(f"mm_hidden_{name}", DOCKER / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_no_host_script_starts_a_detached_process():
    """The WSL window: perf_capture started wsl.exe with DETACHED_PROCESS (no console at all), so the System32 wsl.exe
    stub's child opened a new visible console every perf probe. Every host start uses CREATE_NO_WINDOW instead."""
    for path in sorted(DOCKER.glob("*.py")):
        assert "DETACHED_PROCESS" not in path.read_text(encoding="utf-8"), path.name
    text = (DOCKER / "perf_capture.py").read_text(encoding="utf-8")
    launch = text[text.index("def launch_probe"):text.index("def read_slow")]
    assert '"CREATE_NO_WINDOW"' in launch and "creationflags=flags" in launch


def test_every_python_the_host_starts_has_a_hidden_console(monkeypatch, tmp_path):
    """Under the watchdog's pythonw.exe a Python started as pythonw again had no console, so the live checks' git and
    tasks.py calls each opened a window. The host scripts start python.exe (hidden by CREATE_NO_WINDOW) instead."""
    import sys
    rc = _load("rest_cycle")
    (tmp_path / "pythonw.exe").write_bytes(b""); (tmp_path / "python.exe").write_bytes(b"")
    monkeypatch.setattr(sys, "executable", str(tmp_path / "pythonw.exe"))
    assert rc.console_python() == str(tmp_path / "python.exe")
    monkeypatch.setattr(sys, "executable", str(tmp_path / "python.exe"))
    assert rc.console_python() == str(tmp_path / "python.exe")
    for name in ("watchdog.py", "rest_cycle.py"):
        text = (DOCKER / name).read_text(encoding="utf-8")
        starts = [ln for ln in text.splitlines() if "sys.executable" in ln and not ln.lstrip().startswith("#")
                  and "def console_python" not in ln and "exe = Path(sys.executable)" not in ln]
        assert not starts, (name, starts)


def test_ollama_starts_as_its_windowless_server_never_the_tray_window(tmp_path):
    """The Ollama window: the morning start and an AI use started "ollama app.exe" (a windowed program; CREATE_NO_WINDOW
    hides only console programs). They start `ollama.exe serve` next to it (the app only when the server is missing)."""
    rc = _load("rest_cycle")
    app = tmp_path / "ollama app.exe"
    app.write_bytes(b"")
    assert rc.ollama_start_argv(app) == [str(app)]                       # no server beside it: the app
    (tmp_path / "ollama.exe").write_bytes(b"")
    assert rc.ollama_start_argv(app) == [str(tmp_path / "ollama.exe"), "serve"]
    text = (DOCKER / "rest_cycle.py").read_text(encoding="utf-8")
    assert text.count("ollama_start_argv(") == 4 and "[str(found)]" not in text   # the watchdog, AI use, mm start


def test_every_scheduled_task_and_powershell_start_is_hidden():
    """The PowerShell window: the hourly Compact Disks task ran a visible powershell.exe (fixed 16 Nov). Every installer's
    action runs headless (conhost --headless) or windowless (pythonw.exe); no host script uses Start-Process without
    -WindowStyle Hidden or a ProcessStartInfo without CreateNoWindow."""
    import re
    repo = DOCKER.parents[1]
    for path in sorted(DOCKER.glob("Install-*.ps1")):
        text = path.read_text(encoding="utf-8-sig")
        assert "--headless" in text or "pythonw.exe" in text, path.name
    for path in [*sorted(DOCKER.glob("*.ps1")), *sorted((repo / "scripts").glob("*.ps1"))]:
        text = path.read_text(encoding="utf-8-sig")
        for m in re.finditer(r"Start-Process[^\r\n]*", text):
            assert "-WindowStyle Hidden" in m.group(0), (path.name, m.group(0))
        if "ProcessStartInfo" in text:
            assert text.count("ProcessStartInfo") == text.count("CreateNoWindow = $true"), path.name

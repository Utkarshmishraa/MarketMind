"""T-518 One Ollama (re-review F-05; user decision 9 Oct 2026: the WSL ollama.service serves).

Live laptop, 9 Oct: a Windows ollama.exe held 127.0.0.1:11434 through mirrored networking. The WSL ollama.service
failed every start ("bind: address already in use") and systemd restarted it forever (3361 restarts: the stock
RestartSec=3s never reaches the default start limit of 5 starts in 10 s), while the installer and `marketmind
health` stayed green because they only asked the port. Each test below fails on the old scripts.
"""
from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
GUARD = ROOT / "scripts" / "ollama-port-guard.sh"

needs_shell = pytest.mark.skipif(not (shutil.which("bash") and Path("/usr/bin/grep").exists()),
                                 reason="needs bash and coreutils (run in WSL)")


def text(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


def _guard(tmp_path: Path, mode: str, *, answers: bool, ss_lines: str = "", main_pid: str = "0",
           active: bool = False, cgroup_pids: str = "") -> subprocess.CompletedProcess:
    """Run the guard with fake curl / ss / systemctl first on PATH (the real port and unit are never touched)."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    (bin_dir / "curl").write_text(f"#!/bin/sh\nexit {0 if answers else 7}\n", encoding="ascii")
    lines = tmp_path / "ss.out"
    lines.write_text(ss_lines, encoding="ascii")
    # -p shows pid=... only when the caller may see it; the fake prints what the test gives either way.
    (bin_dir / "ss").write_text(f"#!/bin/sh\ncat {lines.as_posix()}\n", encoding="ascii")
    cg = tmp_path / "cg"
    cg.write_text(cgroup_pids, encoding="ascii")
    (bin_dir / "systemctl").write_text(
        "#!/bin/sh\n"
        'case "$1" in\n'
        f'  is-active) exit {0 if active else 3} ;;\n'
        '  show) case "$*" in *MainPID*) echo ' + main_pid + ' ;; *ControlGroup*) echo "" ;; esac ;;\n'
        "esac\n", encoding="ascii")
    for f in bin_dir.iterdir():
        f.chmod(0o755)
    env = {"PATH": f"{bin_dir.as_posix()}:/usr/bin:/bin"}
    return subprocess.run(["bash", GUARD.as_posix(), mode], env=env, capture_output=True, text=True, timeout=30)


LISTEN_268 = 'LISTEN 0 4096 127.0.0.1:11434 0.0.0.0:* users:(("ollama",pid=268,fd=4))\n'
LISTEN_NOPID = "LISTEN 0 4096 127.0.0.1:11434 0.0.0.0:*\n"


@needs_shell
def test_prestart_refuses_while_a_windows_ollama_answers_on_the_port(tmp_path):
    # Mirrored networking: the Windows listener answers but is invisible to ss inside WSL.
    r = _guard(tmp_path, "pre-start", answers=True)
    assert r.returncode == 1
    assert "outside WSL (probably the Windows Ollama app)" in r.stderr and "T-518" in r.stderr
    assert "remove it from Windows Startup" in r.stderr


@needs_shell
def test_prestart_refuses_when_another_wsl_process_listens(tmp_path):
    r = _guard(tmp_path, "pre-start", answers=False, ss_lines=LISTEN_268)
    assert r.returncode == 1 and "by pid 268 inside WSL" in r.stderr


@needs_shell
def test_prestart_allows_a_free_port(tmp_path):
    r = _guard(tmp_path, "pre-start", answers=False)
    assert r.returncode == 0 and r.stderr == ""


@needs_shell
def test_owner_is_wsl_only_when_ollama_service_listens(tmp_path):
    r = _guard(tmp_path, "owner", answers=True, ss_lines=LISTEN_268, main_pid="268", active=True)
    assert (r.returncode, r.stdout.strip()) == (0, "WSL")


@needs_shell
def test_owner_is_foreign_when_the_port_answers_but_nothing_listens_in_wsl(tmp_path):
    # The 9 Oct state: the API answers (Windows app), ollama.service is crash-looping.
    r = _guard(tmp_path, "owner", answers=True, active=False)
    assert (r.returncode, r.stdout.strip()) == (2, "FOREIGN")


@needs_shell
def test_owner_is_foreign_for_a_stray_ollama_serve_outside_the_unit(tmp_path):
    r = _guard(tmp_path, "owner", answers=True, ss_lines=LISTEN_268, main_pid="999", active=True)
    assert (r.returncode, r.stdout.strip()) == (2, "FOREIGN")


@needs_shell
def test_owner_as_non_root_trusts_the_active_unit(tmp_path):
    # `marketmind health` runs unprivileged: ss shows the listener without pid=..., the unit is active.
    r = _guard(tmp_path, "owner", answers=True, ss_lines=LISTEN_NOPID, active=True)
    assert (r.returncode, r.stdout.strip()) == (0, "WSL")


@needs_shell
def test_owner_is_none_when_nothing_answers(tmp_path):
    r = _guard(tmp_path, "owner", answers=False)
    assert (r.returncode, r.stdout.strip()) == (1, "NONE")


def _dropin(suite: str) -> dict[str, str]:
    m = re.search(r"gwant=\"\$\(printf '%s\\n' (.*?)\)\"\n", suite, re.S)
    assert m, "installer must write the T-518 ollama.service drop-in"
    items = re.findall(r"'([^']*)'|\"([^\"]*)\"", m.group(1))
    lines = [a or b for a, b in items]
    return dict(line.split("=", 1) for line in lines if "=" in line and not line.startswith("#"))


def test_ollama_service_stops_retrying_instead_of_looping_forever():
    suite = text("scripts/install-suite.sh")
    assert "/etc/systemd/system/ollama.service.d/zz-single-runtime.conf" in suite
    d = _dropin(suite)
    burst, window, restart_sec = int(d["StartLimitBurst"]), int(d["StartLimitIntervalSec"]), int(d["RestartSec"])
    # The limit must be reachable: `burst` restarts RestartSec apart fit inside the window (3 s x 5 > 10 s did not).
    assert burst * restart_sec < window
    assert d["ExecStartPre"] == "$OLLAMA_GUARD pre-start"
    assert 'OLLAMA_GUARD=/usr/local/lib/marketmind/ollama-port-guard.sh' in suite
    assert 'install -D -m 0755 "$SUITE_DIR/scripts/ollama-port-guard.sh" "$OLLAMA_GUARD"' in suite


def test_installer_refuses_to_start_the_wsl_service_next_to_a_foreign_ollama():
    suite = text("scripts/install-suite.sh")
    block = suite[suite.index('STEP="local AI runtime"'):suite.index('STEP="AI machine settings"')]
    detect = block.index('[ "$(bash "$OLLAMA_GUARD" owner 2>/dev/null)" = FOREIGN ]')
    refuse = block.index('if [ "$OLLAMA_FOREIGN" -eq 1 ]; then\n    # Never kill')
    start = block.index("systemctl enable --now ollama")
    assert detect < refuse < start
    branch = block[refuse:start]
    assert "warn_ \"A second Ollama (probably the Windows Ollama app) holds 127.0.0.1:11434" in branch
    assert "systemctl stop ollama" in branch and "else" in branch
    assert "taskkill" not in block and "Stop-Process" not in block   # never kills the user's Windows app
    # no model pull into the wrong runtime
    assert 'if [ "$SKIP_MODELS" -eq 0 ] && [ "$OLLAMA_FOREIGN" -eq 1 ]; then' in block


def test_health_checks_who_serves_ollama_not_only_the_port():
    health = text("scripts/marketmind.sh")
    body = health[health.index("health() {"):health.index("\ncmd=")]
    assert "Ollama (local AI)|http://127.0.0.1:11434/api/version|" not in body
    assert 'bash "$SUITE_DIR/scripts/ollama-port-guard.sh" owner' in body
    foreign = body[body.index("FOREIGN)"):]
    assert foreign.startswith("FOREIGN) printf '\\033[31m[FAIL]\\033[0m Ollama (local AI)")


def test_repair_reports_a_windows_ollama_and_never_stops_it():
    repair = text("scripts/Repair-MarketMind.ps1")
    step = repair[repair.index("Step 'Local AI (Ollama)'"):]
    step = step[:step.index("if (-not $o.out) {")]
    assert "Get-Process -Name 'ollama', 'ollama app'" in step and "Todo (\"A Windows Ollama is running" in step
    assert "Stop-Process" not in step
    assert "systemctl reset-failed ollama 2>/dev/null; systemctl restart ollama" in step

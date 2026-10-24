"""T-1468 (23 Oct 19:20 IST): a good live-signals deploy launched from Git Bash reported exit code 127.

Nothing was missing from PATH. Reproduced on the live machine: Run-Docker.ps1 ended with
`$scheduler = (& docker ps ... | Select-Object -First 1)`. In Windows PowerShell 5.1, `Select-Object -First` stops the
pipeline and kills the native command, which leaves `$LASTEXITCODE = -1`; the caller's
`powershell.exe -Command "& Run-Docker.ps1 ...; exit $LASTEXITCODE"` exited -1, which Git Bash shows as 127
(PowerShell shows 255). mm.ps1 was not affected (it runs Run-Docker with -File, whose exit code is the script's).
Guards: no deploy script stops a native command's pipeline early, and Run-Docker.ps1 ends with an explicit exit 0.
"""
import re
from pathlib import Path

from architecture.source_scan import code_lines

ROOT = Path(__file__).resolve().parents[2]
RUN_DOCKER = ROOT / "deploy" / "docker" / "Run-Docker.ps1"
# `& docker|git|wsl.exe|... <args> | ... Select-Object -First`: the native command still writes when the pipe is cut.
NATIVE_THEN_FIRST = re.compile(
    r"&\s*['\"]?(docker|git|wsl|tar|node|python|powershell)(\.exe)?['\"]?\s[^#]*\|[^#]*Select-Object\s+-First",
    re.IGNORECASE)


def _ps1_lines():
    for folder in ("deploy", "scripts"):
        for ps1 in (ROOT / folder).rglob("*.ps1"):
            # T-1706: code only (comments and <# #> help blocks dropped by the one source-scanning helper)
            for n, code in code_lines(ps1, text=ps1.read_text(encoding="utf-8-sig", errors="replace")):
                yield ps1, n, code


def test_the_pattern_matches_the_line_that_broke():
    old = ("        $scheduler = (& docker ps --filter \"label=com.docker.compose.project=$Project\" --filter "
           "'label=com.docker.compose.service=jobs' --format '{{.Names}}' | Select-Object -First 1)")
    assert NATIVE_THEN_FIRST.search(old)
    assert not NATIVE_THEN_FIRST.search("        $scheduler = @(& docker ps --format '{{.Names}}')[0]")


def test_no_deploy_script_cuts_a_native_command_pipeline_with_select_first():
    offenders = [f"{p.relative_to(ROOT)}:{n}: {line.strip()}" for p, n, line in _ps1_lines()
                 if NATIVE_THEN_FIRST.search(line)]
    assert not offenders, "use @(& cmd ...)[0] instead (T-1468):\n" + "\n".join(offenders)


def test_run_docker_ends_with_an_explicit_exit_code():
    lines = [ln.strip() for ln in RUN_DOCKER.read_text(encoding="utf-8-sig").splitlines() if ln.strip()]
    assert lines[-2] == "if ($smokeFailed) { exit 1 }"
    assert lines[-1].startswith("exit 0")


def test_commands_doc_lists_the_known_problem():
    doc = (ROOT / "docs" / "COMMANDS.md").read_text(encoding="utf-8")
    assert "Select-Object -First" in doc and "127" in doc

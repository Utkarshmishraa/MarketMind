"""T-1443 (live 23 Oct 19:1x, recurring): a deploy started from Git Bash failed with
"tar: Cannot connect to D: resolve failed" - a bare `tar.exe` resolves to Git's GNU tar, which reads "D:" as a
remote host. mm.ps1 fixed PATH for itself only; scripts called directly kept failing. Every PowerShell script
must call the Windows tar by its full path."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BARE_TAR = re.compile(r"&\s*['\"]?tar(\.exe)?['\"]?\s", re.IGNORECASE)


def test_no_powershell_script_calls_a_bare_tar():
    offenders = []
    for folder in ("deploy", "scripts"):
        for ps1 in (ROOT / folder).rglob("*.ps1"):
            for n, line in enumerate(ps1.read_text(encoding="utf-8-sig", errors="replace").splitlines(), 1):
                if BARE_TAR.search(line):
                    offenders.append(f"{ps1.relative_to(ROOT)}:{n}: {line.strip()}")
    assert not offenders, "call (Join-Path $env:SystemRoot 'System32\tar.exe'):\n" + "\n".join(offenders)

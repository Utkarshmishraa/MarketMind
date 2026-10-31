"""T-1204: the WSL/systemd runtime is retired. The dev helper scripts and the VS Code tasks that restarted the old
mia-* units were the last tracked files that called systemctl. They are deleted, and this keeps them from coming back. (T-1526: scripts/session_report.py
is deleted; P19: mm_logs.py, session_bundle.py and session_transfer.py too, so no exception is left.)"""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SUFFIXES = {".py", ".sh", ".ps1", ".cmd", ".json", ".yaml", ".yml"}
CALL = re.compile(r"systemctl\s+(restart|start|stop|enable|disable|is-active|show)")


def tracked() -> list[str]:
    out = subprocess.run(["git", "-C", str(ROOT), "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
                         capture_output=True)
    if out.returncode == 0:
        return [p for p in out.stdout.decode("utf-8").split("\0") if p]
    # T-1561: the release gate runs this on a `git archive` export (no .git): every file of the export is the commit
    return [p.relative_to(ROOT).as_posix() for p in ROOT.rglob("*")
            if p.is_file() and not ({"node_modules", ".git", ".next"} & set(p.relative_to(ROOT).parts))]


def test_no_tracked_runtime_file_calls_systemctl():
    bad = []
    for rel in tracked():
        path = ROOT / rel
        if (Path(rel).suffix not in SUFFIXES or not path.is_file()
                or rel.startswith(("docs/", "evidence/", "ai/docs/", "tests/", "core/evidence/"))
                or "/tests/" in rel or "node_modules" in rel):
            continue
        for n, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            if CALL.search(line):
                bad.append(f"{rel}:{n}: {line.strip()[:100]}")
    assert bad == [], "\n".join(bad)


def test_the_retired_dev_helpers_are_gone():
    for rel in ("core/scripts/dev/deploy-client.sh", "core/scripts/dev/status-loop.sh", "core/scripts/dev/watch-service.sh",
                "core/.vscode/tasks.json"):
        assert not (ROOT / rel).exists(), rel


def test_operations_doc_gives_no_systemd_commands():
    """T-1205 (live check 24 Oct on 387f5b60): docs/OPERATIONS.md still told the reader to run systemctl / journalctl
    for the archive, batches, ban list, signal engine and an offline VACUUM. The Docker stack has no units: those
    sections now give the jobs / collector container commands or mm.ps1 verbs (docs/COMMANDS.md)."""
    text = (ROOT / "docs" / "OPERATIONS.md").read_text(encoding="utf-8")
    bad = [f"{n}: {l.strip()[:100]}" for n, l in enumerate(text.splitlines(), 1)
           if re.search(r"\b(systemctl|journalctl)\b|\.timer\b|mia-collector|core\.target", l)]
    assert bad == [], "\n".join(bad)

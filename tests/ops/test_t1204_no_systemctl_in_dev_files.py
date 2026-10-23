"""T-1204: the WSL/systemd runtime is retired. The dev helper scripts and the VS Code tasks that restarted the old
mia-* units were the last tracked files outside the three kept report tools that call systemctl. They are deleted, and this keeps them from coming back. (Comments naming `marketmind update`
in personal_trades.py and mm_policy.py remain: separate follow-up.)"""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
# kept on purpose (imported by mia tests; their journald/systemctl probes degrade when absent), ticketed separately
KEPT = {"scripts/mm_logs.py", "scripts/session_bundle.py", "scripts/session_report.py"}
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
        if (rel in KEPT or Path(rel).suffix not in SUFFIXES or not path.is_file()
                or rel.startswith(("docs/", "evidence/", "aiad/docs/", "tests/", "mia/evidence/"))
                or "/tests/" in rel or "node_modules" in rel):
            continue
        for n, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            if CALL.search(line):
                bad.append(f"{rel}:{n}: {line.strip()[:100]}")
    assert bad == [], "\n".join(bad)


def test_the_retired_dev_helpers_are_gone():
    for rel in ("mia/scripts/dev/deploy-client.sh", "mia/scripts/dev/status-loop.sh", "mia/scripts/dev/watch-service.sh",
                "mia/.vscode/tasks.json"):
        assert not (ROOT / rel).exists(), rel

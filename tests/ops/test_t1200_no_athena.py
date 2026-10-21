"""T-1200 (owner, 21-22 Oct 2026: "athena is now mia... remove Athena completely"): the retired product name appears
in no tracked file, file name or path, except in the historical records listed below, which are kept as written.

The one-time host folder rename in deploy/docker (athena-state -> server-state, athena-candles -> server-candles) and
the old T-1201 service-label cleanup must name the old folders and labels. Those lines are allowed only in the
migration files and only when they carry the marker "T-1202", the ticket that deletes them after the first deploy.
"""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WORD = re.compile(r"athena", re.IGNORECASE)

# Historical records: what was said or measured at the time; rewriting them would falsify the record.
HISTORY = (
    "docs/board.json",                      # the task database dump (ticket text written at the time)
    "docs/BOARD.md",                        # generated from docs/board.json
    "docs/board-archive/",                  # closed tickets
    "docs/audit/",                          # October 2026 audit evidence and its tools
    "docs/reviews/",                        # review reports
    "docs/handover/",                       # dated handovers
    "docs/handoffs/",                       # dated handoffs
    "docs/designs/",                        # design records of shipped tickets
    "docs/releases/",                       # release notes
    "docs/architecture/target-2026-10/MASTER-SPEC.md",   # the frozen target specification
    "docs/transformation/LEDGER.md",        # the transformation ledger (dated entries)
    "evidence/",                            # captured evidence
    "mia/evidence/",                        # captured evidence (MIA)
    "mia/docs/PROJECT_TRACKER.md",          # superseded tracker, kept for its history
    "aiad/docs/audits/",                    # AIAD's founding reuse audit
    "aiad/docs/trials/",                    # trial records
    "aiad/docs/governance/",                # change record
    "aiad/docs/MASTER_BUILD_SPECIFICATION.md",   # AIAD's founding specification
    "aiad/docs/CLAUDE_REVIEW.md",           # founding review
    "aiad/docs/INITIAL_BOARD.md",           # founding board
    "aiad/docs/evaluation/knowledge_heldout_v1.json",   # frozen evaluation corpus (T-118 scores depend on its text)
)
# The one-time migration (removed by T-1202): only lines that carry the T-1202 marker may name the old folders/labels.
MIGRATION = (
    "deploy/docker/run-docker.sh",
    "deploy/docker/Run-Docker.ps1",
    "tests/ops/test_t1200_data_folder_rename.py",
    "tests/ops/test_t1201_role_names.py",
)
SELF = "tests/ops/test_t1200_no_athena.py"


# Written by the test run itself inside a release-gate copy (bytecode, caches, installed packages), never committed.
RUNTIME_DIRS = {"__pycache__", ".pytest_cache", "node_modules", ".next"}


def tracked_files() -> list[str]:
    if (ROOT / ".git").exists():
        # tracked plus new, not ignored files (a new file is checked before its first commit)
        out = subprocess.run(["git", "-C", str(ROOT), "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
                             capture_output=True, check=True).stdout
        return [p for p in out.decode("utf-8").split("\0") if p]
    # The release gate runs on a `git archive` export of the exact commit (no .git): every file in it is tracked.
    files = []
    for path in sorted(ROOT.rglob("*")):
        rel = path.relative_to(ROOT)
        if path.is_file() and not RUNTIME_DIRS & set(rel.parts) and path.suffix != ".pyc":
            files.append(rel.as_posix())
    return files


def is_history(path: str) -> bool:
    return any(path == h or (h.endswith("/") and path.startswith(h)) for h in HISTORY)


def offenders() -> list[str]:
    found = []
    for path in tracked_files():
        if path == SELF or is_history(path):
            continue
        if WORD.search(path):
            found.append(f"{path}: file name")
        file = ROOT / path
        if not file.is_file():
            continue   # deleted in the working tree, not yet committed
        try:
            text = file.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue   # binary (images, fonts)
        for number, line in enumerate(text.splitlines(), 1):
            if WORD.search(line) and not (path in MIGRATION and "T-1202" in line):
                found.append(f"{path}:{number}: {line.strip()[:120]}")
    return found


def test_no_athena_outside_the_historical_records():
    found = offenders()
    assert not found, "the retired name is still used:\n" + "\n".join(found[:80])


def test_the_allowlist_holds_only_existing_paths():
    files = tracked_files()
    for entry in HISTORY + MIGRATION:
        assert any(f == entry or (entry.endswith("/") and f.startswith(entry)) for f in files), entry


def test_the_guard_catches_the_name_in_code_and_in_file_names(tmp_path):
    assert WORD.search("ATHENA_INTERNAL_URL") and WORD.search("mia/athena/app/ai") and WORD.search("Athena page")
    assert not is_history("scripts/release-gate.sh") and is_history("docs/handoffs/CODEX.md")

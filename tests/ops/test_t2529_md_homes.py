"""T-2529 (owner, 31 Oct 2026: "md files should be limited but must contain information about the project", "never
create multiple md files"): Markdown lives only in the home docs (docs/PROCESS.md section 10). A new fact goes into
its home; a review, study or report is not committed as a new .md file.

Fails when a .md file exists outside the allowlist below, or when a relative link between the kept md files does not
resolve. The allowlist names every file and why it is kept; it only shrinks or gets a reasoned, ticketed entry."""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

HOMES = {
    # the read-first docs and agent instructions
    "README.md", "CLAUDE.md", "AGENTS.md", "core/AGENTS.md", "core/CLAUDE.md", "ai/AGENTS.md", "ai/CLAUDE.md",
    "docs/ARCHITECTURE.md", "docs/COMMANDS.md", "docs/OPERATIONS.md", "docs/DECISIONS.md", "docs/PROCESS.md",
    "docs/CURRENT_STATE.md", "docs/CODEX_PROMPT.md", "docs/MIGRATION_CHECKLIST.md", "docs/AI_MIGRATION_PLAN.md",
    "docs/designs/T-2507-one-job-per-page.md",           # the current UI design (read by web tests)
    "docs/architecture/routes-and-environments.md",       # read by tests/ops/test_t1575_routes_and_environments.py
    "docs/architecture/target-2026-10/README.md",         # the owner's target diagram index (core/web t1168 test)
    "docs/architecture/target-2026-10/MASTER-SPEC.md",    # the owner's own specification (core/web t1168 test)
    ".github/pull_request_template.md",                   # GitHub reads it; tests/ops/architecture/test_governance_files.py
}
GENERATED = {
    "docs/BOARD.md",                  # scripts/tasks.py export (scripts/regen.py)
    "docs/BATCHES_AND_CALENDAR.md",   # scripts/batches_table.py (scripts/regen.py)
    "ai/docs/guides/doctor.md",       # written by the ai-019 trial (ai/src/aiad/cli/main.py)
}
READ_BY_CODE = {
    "docs/board-archive/2026-10.md",               # scripts/tasks.py next_id counts its ids
    "docs/reviews/2026-10/t857-preregistration.md",  # core/ideas/paper_replay.py refuses a candidate without it
}
SKILLS = re.compile(r"^\.claude/skills/[^/]+/SKILL\.md$")
# the recorded trading and test evidence (CLAUDE.md: kept apart from operational logs, never rewritten): its notes stay
# as they were recorded, and their links point at the docs of their day
EVIDENCE = re.compile(r"^(core/)?evidence/")
ALLOWED = HOMES | GENERATED | READ_BY_CODE
# links inside these are not ours to rewrite: generated from docs/board.json, or the owner's frozen text
LINKS_NOT_CHECKED = {"docs/BOARD.md", "docs/architecture/target-2026-10/MASTER-SPEC.md"}
# folders never part of the repository's docs (installed packages, build output, local data, worktrees)
SKIP_DIRS = {".git", "node_modules", ".next", "local-data", "__pycache__", ".pytest_cache", ".venv", ".venv-win",
             ".collaboration", ".docker-context", "worktrees"}
LINK = re.compile(r"\[[^\]]*\]\(([^)\s]+)\)")


def md_files(root: Path = ROOT) -> list[str]:
    out = []
    stack = [root]
    while stack:
        here = stack.pop()
        for p in here.iterdir():
            if p.is_dir():
                if p.name not in SKIP_DIRS and not p.is_symlink():
                    stack.append(p)
            elif p.suffix.lower() == ".md":
                out.append(p.relative_to(root).as_posix())
    return sorted(out)


def outside(files: list[str]) -> list[str]:
    return [f for f in files if f not in ALLOWED and not SKILLS.match(f) and not EVIDENCE.match(f)]


def broken_links(root: Path, files: list[str]) -> list[str]:
    bad = []
    for rel in files:
        if rel in LINKS_NOT_CHECKED or EVIDENCE.match(rel):
            continue
        text = (root / rel).read_text(encoding="utf-8", errors="replace")
        text = re.sub(r"```.*?```", "", text, flags=re.S)   # code blocks are not links
        for target in LINK.findall(text):
            if re.match(r"^[a-z][a-z0-9+.-]*:", target, re.I) or target.startswith(("#", "/")):
                continue   # URLs, mailto, in-page anchors and app routes
            path = target.split("#", 1)[0]
            if path and not (root / rel).parent.joinpath(path).exists():
                bad.append(f"{rel} -> {target}")
    return bad


def test_md_files_live_only_in_their_homes():
    files = md_files()
    assert "docs/COMMANDS.md" in files, "the walk found no docs: the test would prove nothing"
    extra = outside(files)
    assert not extra, ("Markdown outside the T-2529 homes (docs/PROCESS.md section 10): fold the still-true facts "
                       "into a home and delete the file:\n" + "\n".join(extra))


def test_every_allowlisted_file_exists():
    missing = sorted(f for f in ALLOWED if not (ROOT / f).is_file())
    assert not missing, f"allowlist names files that are gone (drop them here): {missing}"


def test_relative_links_between_md_files_resolve():
    bad = broken_links(ROOT, md_files())
    assert not bad, "relative links that do not resolve:\n" + "\n".join(bad)


def test_the_checks_catch_a_stray_doc_and_a_dead_link(tmp_path):
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "COMMANDS.md").write_text("[ok](OPERATIONS.md) [gone](old/REVIEW.md) [web](https://x.y)\n",
                                                   encoding="utf-8")
    (tmp_path / "docs" / "OPERATIONS.md").write_text("# ops\n", encoding="utf-8")
    (tmp_path / "docs" / "2026-10-31-review.md").write_text("# a review\n", encoding="utf-8")
    (tmp_path / "evidence" / "sessions").mkdir(parents=True)
    (tmp_path / "evidence" / "sessions" / "REPORT.md").write_text("[then](../../docs/OLD.md)\n", encoding="utf-8")
    (tmp_path / "node_modules").mkdir()
    (tmp_path / "node_modules" / "x.md").write_text("# pkg\n", encoding="utf-8")
    files = md_files(tmp_path)
    assert outside(files) == ["docs/2026-10-31-review.md"]
    assert broken_links(tmp_path, files) == ["docs/COMMANDS.md -> old/REVIEW.md"]

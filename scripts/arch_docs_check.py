#!/usr/bin/env python3
"""T-2104 (29 Oct 2026): architecture docs follow architecture changes.

A branch whose diff against its merge base with main touches the stack's shape -- deploy/docker/compose.yaml,
deploy/docker/services.json, deploy/docker/data-volumes.json, docs/architecture/owners.yaml, or a store schema (an added
or removed CREATE TABLE / CREATE INDEX line in a non-test file under core/) -- must also touch docs/ARCHITECTURE.md or a
generated architecture doc (docs/architecture/diagrams/, core/web/public/architecture/current/). Otherwise the
architecture lane fails with a plain message naming what to update.

The only skip: every non-merge commit in the branch that touches the file carries a line
    [arch-docs: no change] <reason, at least 10 characters>

    python scripts/arch_docs_check.py record --repo <dir> [--commit <sha>] --out <file.json>
        reads git (merge base with origin/main, else main) and writes the branch record (changed files, schema files,
        commits with their messages and files). The dev gate runs it on the real repository before the guard lane,
        because the lane runs on a git archive that has no history (MM_ARCH_DIFF names the record).
    python scripts/arch_docs_check.py check --record <file.json> | --repo <dir> [--commit <sha>]
        prints the problems; exit 1 when there is one.
Guard: tests/ops/architecture/test_arch_docs_follow_changes.py (in the guard manifest via tests/ops/architecture).
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from git_env import strip_git_env  # noqa: E402  (T-1628: never inherit GIT_DIR / GIT_WORK_TREE)

# what changed -> the part of docs/ARCHITECTURE.md that describes it
TRIGGERS = {
    "deploy/docker/compose.yaml": "section 1 'Services and deploy model'",
    "deploy/docker/compose.feed.yaml": "section 1 'Services and deploy model'",   # T-2123: the collector's project
    "deploy/docker/services.json": "section 1 'Services and deploy model'",
    "deploy/docker/data-volumes.json": "section 4 'Stores and writers'",
    "docs/architecture/owners.yaml": "section 2 (generated: python scripts/regen.py --all) or section 10 'Open gaps'",
}
SCHEMA_HINT = "section 4 'Stores and writers'"
DOC = "docs/ARCHITECTURE.md"
GENERATED_DOCS = ("docs/architecture/diagrams/", "core/web/public/architecture/current/")
SCHEMA = re.compile(r"\bCREATE\s+(?:UNIQUE\s+)?(?:TABLE|INDEX)\b", re.IGNORECASE)
SKIP = re.compile(r"^\s*\[arch-docs: no change\][ \t]*(?P<reason>[^\n]*)$", re.MULTILINE)
MIN_REASON = 10
MAIN_REFS = ("origin/main", "main")


def is_doc(path: str) -> bool:
    return path == DOC or path.startswith(GENERATED_DOCS)


def is_store_code(path: str) -> bool:
    """A non-test file under core/ (tests create throwaway tables all the time)."""
    if not path.startswith("core/"):
        return False
    parts = path.split("/")
    name = parts[-1]
    return not ("tests" in parts or "__tests__" in parts or name.startswith("test_") or name == "conftest.py"
                or re.search(r"\.(test|spec)\.[cm]?[jt]sx?$", name))


def schema_files(unified_diff: str) -> list[str]:
    """Files of a `git diff -U0` whose added or removed lines hold CREATE TABLE / CREATE INDEX."""
    found, current, header = set(), None, False
    for line in unified_diff.splitlines():
        if line.startswith("diff --git "):
            current, header = None, True   # file headers until the first hunk (a removed '-- sql' line is content)
            continue
        if header:
            if line.startswith("@@"):
                header = False
            elif line.startswith(("+++ ", "--- ")):
                target = line[4:].strip()
                if target != "/dev/null":
                    current = target[2:] if target[:2] in ("a/", "b/") else target
            continue
        if current and line[:1] in ("+", "-") and SCHEMA.search(line[1:]) and is_store_code(current):
            found.add(current)
    return sorted(found)


def skip_reason(message: str) -> str | None:
    """The reason of a valid skip line, or None (no line, or a line without a real reason)."""
    for m in SKIP.finditer(message or ""):
        reason = m.group("reason").strip()
        if len(reason) >= MIN_REASON:
            return reason
    return None


def problems(changed, schema, commits) -> list[str]:
    """changed: files in the branch diff; schema: store-code files whose schema lines changed;
    commits: [{"message": str, "files": [str]}] for every non-merge commit in the branch."""
    changed = set(changed)
    if any(is_doc(p) for p in changed):
        return []
    wanted = {p: TRIGGERS[p] for p in changed if p in TRIGGERS}
    wanted.update({p: SCHEMA_HINT for p in schema if p not in wanted})
    out = []
    for path in sorted(wanted):
        touching = [c for c in commits if path in c.get("files", [])]
        if touching and all(skip_reason(c.get("message", "")) for c in touching):
            continue
        what = "its store schema: a CREATE TABLE / CREATE INDEX line" if path in schema and path not in TRIGGERS \
            else "the stack's shape"
        out.append(f"{path} changed ({what}) since the merge base with main, but {DOC} did not: update its "
                   f"{wanted[path]}, or, when the architecture really did not change, add the commit line "
                   f"'[arch-docs: no change] <reason>' to every commit that touches {path}.")
    return out


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-c", "safe.directory=*", "-c", "core.quotepath=off", "-C", str(repo), *args],
                          check=True, capture_output=True, text=True, encoding="utf-8", env=strip_git_env()).stdout


def record(repo: Path, commit: str = "HEAD") -> dict:
    sha = _git(repo, "rev-parse", "--verify", f"{commit}^{{commit}}").strip()
    main = next((r for r in MAIN_REFS if subprocess.run(
        ["git", "-c", "safe.directory=*", "-C", str(repo), "rev-parse", "-q", "--verify", f"{r}^{{commit}}"],
        capture_output=True, env=strip_git_env()).returncode == 0), None)
    if main is None:
        raise SystemExit(f"arch_docs_check: no {' or '.join(MAIN_REFS)} in {repo}; cannot find the merge base")
    base = _git(repo, "merge-base", main, sha).strip()
    changed = [p for p in _git(repo, "diff", "--name-only", base, sha).splitlines() if p]
    schema = schema_files(_git(repo, "diff", "-U0", "--no-color", base, sha, "--", "core/"))
    commits = []
    for chunk in _git(repo, "log", "--no-merges", "--format=%x1e%H%x1f%B%x1f", "--name-only",
                      f"{base}..{sha}").split("\x1e"):
        if not chunk.strip():
            continue
        head, message, files = (chunk.split("\x1f", 2) + ["", ""])[:3]
        commits.append({"sha": head.strip(), "message": message, "files": [f for f in files.splitlines() if f]})
    return {"schema": "mm.arch_docs_record.v1", "main": main, "base": base, "commit": sha,
            "changed": changed, "schema_files": schema, "commits": commits}


def check_record(rec: dict) -> list[str]:
    return problems(rec["changed"], rec["schema_files"], rec["commits"])


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("record")
    r.add_argument("--repo", required=True)
    r.add_argument("--commit", default="HEAD")
    r.add_argument("--out", required=True)
    c = sub.add_parser("check")
    c.add_argument("--record")
    c.add_argument("--repo")
    c.add_argument("--commit", default="HEAD")
    args = ap.parse_args(argv)
    if args.cmd == "record":
        Path(args.out).write_text(json.dumps(record(Path(args.repo), args.commit), indent=1), encoding="utf-8")
        return 0
    if not (args.record or args.repo):
        ap.error("check needs --record or --repo")
    rec = (json.loads(Path(args.record).read_text(encoding="utf-8")) if args.record
           else record(Path(args.repo), args.commit))
    found = check_record(rec)
    for line in found:
        print(f"[FAIL] architecture docs: {line}")
    if not found:
        print(f"[PASS] architecture docs follow the branch ({len(rec['changed'])} changed file(s) since {rec['base'][:8]})")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())

"""Check repository workflow metadata; human identity is enforced by PR review."""
import argparse
import json
import subprocess
import sys
from pathlib import Path, PurePosixPath

# The AIAD package root (the directory holding scripts/ and docs/governance/). In the MarketMind monorepo it is
# <toplevel>/aiad, not the Git toplevel (T-221), so every path below is resolved relative to it: the record and
# gates are read from here, and Git runs here with --relative, so paths and scopes stay package-relative
# ("src/aiad/...") and only changes inside the package are checked. In a standalone AIAD clone the package
# root is the toplevel and nothing changes.
PACKAGE_ROOT = Path(__file__).resolve().parent.parent


def git(*args):
    return subprocess.check_output(["git", *args], text=True, cwd=PACKAGE_ROOT).strip()


RECORD_FILE = "docs/governance/CHANGE_RECORD.json"


def covered(path, scopes):
    return any(path.startswith(s) if s.endswith("/") else path == s for s in scopes)


def validate(record, gates, paths, branch, ci=False):
    errors = []
    required = {"ticket", "kind", "owner", "phase", "dependencies", "allowed_paths",
                "validation_commands", "reviewer", "review_status", "skills", "notes"}
    if not required.issubset(record):
        return ["Missing change-record fields: " + ", ".join(sorted(required - record.keys()))]
    if record["kind"] not in {"documentation", "governance", "implementation"}:
        errors.append("Unknown change kind")
    if not record["ticket"] or not record["owner"] or not record["reviewer"]:
        errors.append("Ticket, owner and reviewer are required")
    if not isinstance(record["phase"], int) or isinstance(record["phase"], bool):
        errors.append("Phase must be an integer")
    if not isinstance(record["allowed_paths"], list) or not record["allowed_paths"]:
        return errors + ["Explicit write scopes required"]
    scopes = record["allowed_paths"]
    for scope in scopes:
        if not isinstance(scope, str) or not scope or scope.startswith("/") or "\\" in scope or ":" in scope or "*" in scope or any(p in {".", ".."} for p in scope.split("/")):
            errors.append("Unsafe or whole-repository scope: " + str(scope))
    if not ci and (branch in {"main", "develop"} or not branch.startswith(("codex/", "claude/", "qwen/"))):
        errors.append("Use an agent feature branch, not main/develop or detached HEAD")
    governance_prefixes = ("docs/governance/", ".github/", ".agents/", ".claude/", ".codex/", "skills/", "tests/governance/")
    governance_names = {"AGENTS.md", "AGENTS.override.md", "CLAUDE.md", "SKILL.md"}
    for path in paths:
        if not covered(path, scopes):
            errors.append("Outside ticket scope: " + path)
        protected = path.startswith(governance_prefixes) or PurePosixPath(path).name in governance_names or path == "scripts/check_workflow.py"
        # The change record describes every change, so any ticket may update it if scoped.
        is_record = path == RECORD_FILE
        if protected and not is_record and record["kind"] != "governance":
            errors.append("Governance ticket required: " + path)
        # Fail closed: only ordinary Markdown docs/README are documentation.
        if record["kind"] == "documentation" and not is_record and not (path == "README.md" or path.startswith("docs/") and path.endswith(".md")):
            errors.append("Non-documentation file in documentation ticket: " + path)
        if record["kind"] == "governance" and not (protected or path == ".gitignore"):
            errors.append("Product work cannot be hidden in governance ticket: " + path)
        name = PurePosixPath(path).name.lower()
        if name.startswith(".env") and name != ".env.example" or name.endswith((".pem", ".key", ".p12", ".pfx")):
            errors.append("Sensitive file cannot be included: " + path)
        if record["owner"].lower() == "qwen" and any(part in {"security", "gateway", "governance"} for part in PurePosixPath(path).parts):
            errors.append("Qwen cannot own security/governance: " + path)
    if record["kind"] == "implementation":
        phase = record["phase"] if isinstance(record["phase"], int) else -1
        needed = ["architecture"]
        if phase >= 2 or record["owner"].lower() == "qwen":
            needed.append("qwen_onboarding")
        if any(p.startswith(("gateway/", "src/aiad/gateway/")) for p in paths):
            # Gate protects enabling credentials, not designing credential-free gateway code.
            errors.append("Gateway implementation requires a separately reviewed release scope; default checker fails closed")
        for gate in needed:
            entry = gates.get(gate, {})
            if entry.get("status") != "approved" or not entry.get("evidence"):
                errors.append("Required gate not verified: " + gate)
        if any(d.get("status") != "DONE" or not d.get("evidence") for d in record["dependencies"]):
            errors.append("Dependencies need DONE status and evidence")
    if not record["validation_commands"]:
        errors.append("Validation commands required")
    if record["review_status"] not in {"pending", "changes_requested", "approved"}:
        errors.append("Invalid review status")
    if record["review_status"] == "approved" and record["owner"] == record["reviewer"]:
        errors.append("Required independent review cannot be self-approval")
    return errors


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", required=True)
    parser.add_argument("--ci", action="store_true")
    args = parser.parse_args()
    root = PACKAGE_ROOT
    record = json.loads((root / RECORD_FILE).read_text(encoding="utf-8"))
    gates = json.loads((root / "docs/governance/GATES.json").read_text(encoding="utf-8"))
    paths = set(git("diff", "--name-only", "--no-renames", "--relative", args.base, "--", ".").splitlines())
    if not args.ci:
        # ls-files lists paths relative to the working directory (the package root) and only below it.
        untracked = git("ls-files", "--others", "--exclude-standard", "--", ".").splitlines()
        paths.update(p for p in untracked if covered(p, record["allowed_paths"]))
        preserved = [p for p in untracked if not covered(p, record["allowed_paths"])]
        if preserved:
            print("Unrelated untracked files preserved (not validated for inclusion): " + ", ".join(preserved))
    errors = validate(record, gates, sorted(paths), git("branch", "--show-current"), args.ci)
    if errors:
        print("Workflow gate FAILED:\n" + "\n".join("- " + e for e in errors))
        return 1
    print(f"Workflow metadata passed: {record['ticket']}, {len(paths)} scoped files. Human review remains required.")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, TypeError, AttributeError, OSError, subprocess.CalledProcessError) as exc:
        print("Workflow gate FAILED: invalid/missing record or Git state: " + str(exc))
        sys.exit(1)

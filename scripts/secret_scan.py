#!/usr/bin/env python3
"""Secret scan of the whole git history (T-3734: "secret scan of git history"). Read-only, offline, no network.

A secret removed from the tree is still in the history, so this walks every added line of every commit on every branch
(`git log --all -p -U0`) and looks for the shapes of real credentials: private-key blocks, cloud and code-host tokens,
chat-bot tokens, and a credential-named variable assigned a long literal value. It NEVER prints a value: a finding
shows the commit, the file, the kind and the first four characters masked.

  python scripts/secret_scan.py [repo]        exit 0 = nothing found, 1 = findings (listed), 2 = git could not be read

Placeholders (REDACTED, xxxx, <...>, ${...}, an environment read, an example) are not findings. A real hit is revoked at
its provider first; rewriting history is the owner's decision, never this script's.
"""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from git_env import strip_git_env  # noqa: E402

CREDENTIAL_NAME = r"(?:api[_-]?secret|api[_-]?key|access[_-]?token|request[_-]?token|refresh[_-]?token|enctoken|client[_-]?secret|password|passwd|bot[_-]?token)"
PATTERNS = (
    ("private key block", re.compile(r"-----BEGIN (?:RSA |EC |DSA |OPENSSH |PGP )?PRIVATE KEY(?: BLOCK)?-----")),
    ("AWS access key id", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("GitHub token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{36,}\b|\bgithub_pat_[A-Za-z0-9_]{50,}\b")),
    ("Slack token", re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{20,}\b")),
    ("Anthropic or OpenAI style key", re.compile(r"\bsk-(?:ant-)?[A-Za-z0-9_-]{32,}\b")),
    ("chat bot token", re.compile(r"\b\d{8,10}:[A-Za-z0-9_-]{35}\b")),
    ("credential assigned a literal",
     re.compile(rf"(?i)\b{CREDENTIAL_NAME}[\"']?\s*[=:]\s*[\"']?([A-Za-z0-9+/_\-]{{20,}})[\"']?")),
)
PLACEHOLDER = re.compile(r"(?i)redacted|x{4,}|\*{3,}|<[^>]*>|\$\{|\$\(|example|changeme|placeholder|your[_-]|dummy|fake|"
                         r"test[_-]?(?:token|key|secret)|os\.environ|getenv|environ\[|\.env\b|abcdef|0{8,}|1234567")
MASK = 4
# Reviewed false positives: (file path in the history, kind) -> why. A fixture of a redaction test builds a fake key block.
KNOWN_FIXTURES = {
    ("aiad/tests/test_tools_redaction.py", "private key block"):
        "19 Nov 2026 review: a redaction test's made-up key block (fixture text, not a credential)",
}


def mask(value: str) -> str:
    return value[:MASK] + "***" if len(value) > MASK else "***"


def scan_line(line: str) -> list[tuple[str, str]]:
    """[(kind, masked value)] for one added line. A line that reads like a placeholder or an environment lookup is clean."""
    found = []
    for kind, pattern in PATTERNS:
        for m in pattern.finditer(line):
            value = m.group(1) if m.groups() else m.group(0)
            if PLACEHOLDER.search(line) or PLACEHOLDER.search(value):
                continue
            if kind == "credential assigned a literal" and not (re.search(r"\d", value) and re.search(r"[A-Za-z]", value)):
                continue   # a long plain word or number is a name or a count, not a key
            found.append((kind, mask(value)))
    return found


def scan_history(repo: Path | str, runner=None) -> tuple[list[dict], int]:
    """(findings, commits scanned). Each finding: commit (12 chars), file, kind, masked. Raises RuntimeError when git
    cannot be read."""
    cmd = ["git", "-C", str(repo), "log", "--all", "-p", "-U0", "--no-color", "--no-ext-diff", "--format=@@commit %H"]
    proc = (runner or subprocess.Popen)(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8",
                                        errors="replace", env=strip_git_env())
    findings, commits, commit, path = [], 0, "", ""
    seen: set[tuple] = set()
    for raw in proc.stdout:
        line = raw.rstrip("\n")
        if line.startswith("@@commit "):
            commit, path = line[9:21], ""
            commits += 1
        elif line.startswith("+++ "):
            path = line[6:] if line.startswith("+++ b/") else line[4:]
        elif line.startswith("+") and len(line) < 4000:
            for kind, masked in scan_line(line[1:]):
                key = (commit, path, kind, masked)
                if key not in seen and (path, kind) not in KNOWN_FIXTURES:
                    seen.add(key)
                    findings.append({"commit": commit, "file": path, "kind": kind, "masked": masked})
    code = proc.wait()
    if code != 0:
        raise RuntimeError((proc.stderr.read() or "git log failed")[:300])
    return findings, commits


def main(argv: list[str]) -> int:
    repo = Path(argv[1]) if len(argv) > 1 else Path(__file__).resolve().parents[1]
    try:
        findings, commits = scan_history(repo)
    except (RuntimeError, OSError) as exc:
        print(f"SECRET SCAN could not read git: {exc}")
        return 2
    for f in findings:
        print(f"{f['commit']}  {f['file']}  {f['kind']}  {f['masked']}")
    print(f"SECRET SCAN {'FOUND ' + str(len(findings)) if findings else 'CLEAN'}: {commits} commits scanned"
          + (": revoke each at its provider first; rewriting history is the owner's call" if findings else ""))
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))

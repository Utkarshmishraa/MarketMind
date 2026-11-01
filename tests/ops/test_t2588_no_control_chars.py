"""T-2588 (1 Nov 2026): the 31 Oct rename (67c723ef0) wrote a backspace character (0x08) wherever a regex said \\b, in 8
files: the Dev board counted 36 decided decisions as "needs you", the job retry policy missed connection errors, and
six tests stopped checking anything. A tracked source file never holds a C0 control character other than tab, newline
and carriage return; this guard fails on any other one and names the file and line."""
from __future__ import annotations

import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCE = (".py", ".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".ps1", ".sh", ".yaml", ".yml", ".json", ".md", ".css",
          ".toml", ".txt", ".html", ".sql")
ALLOWED = {9, 10, 13}


def control_chars(paths: list[str], root: Path = ROOT) -> list[str]:
    bad = []
    for rel in paths:
        try:
            data = (root / rel).read_bytes()
        except OSError:
            continue
        for number, line in enumerate(data.split(b"\n"), 1):
            hits = sorted({b for b in line if b < 32 and b not in ALLOWED})
            if hits:
                bad.append(f"{rel}:{number}: control character(s) {', '.join(hex(b) for b in hits)}")
    return bad


def tracked_sources() -> list[str]:
    out = subprocess.run(["git", "-C", str(ROOT), "ls-files"], capture_output=True, text=True, check=False).stdout
    return [p for p in out.splitlines() if p.endswith(SOURCE)]


def test_no_tracked_source_file_holds_a_control_character():
    files = tracked_sources()
    if not files:   # an archive copy without git: walk the tree instead
        files = [p.relative_to(ROOT).as_posix() for p in ROOT.rglob("*")
                 if p.is_file() and p.suffix in SOURCE and "node_modules" not in p.parts and ".git" not in p.parts]
    assert len(files) > 100, "the scan found almost no files: it would prove nothing"
    bad = control_chars(files)
    assert not bad, "control characters in source (a lost backslash escape?):\n" + "\n".join(bad[:40])


def test_the_scan_catches_a_backspace_in_a_regex(tmp_path):
    (tmp_path / "a.py").write_bytes(b"import re\nX = re.compile(r'^(done)" + bytes([8]) + b"')\n")
    (tmp_path / "b.py").write_bytes(b"ok = 1\r\n\tpass\n")
    assert control_chars(["a.py", "b.py"], tmp_path) == ["a.py:2: control character(s) 0x8"]

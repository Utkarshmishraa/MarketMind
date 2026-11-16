"""T-1200 (owner, 21-22 Oct 2026: the old product name is retired completely; the service is "server").

Replaces the T-970 served-text guard: the retired name (built from parts below so this file never contains it) must
not appear anywhere in the core Python services, their tests or the config they read: not in code, names, env var
names, log keys, comments, docstrings, served text or file paths. The web app (core/web) has its own guard.
"""
from __future__ import annotations

import re
from pathlib import Path

CORE = Path(__file__).resolve().parents[2]
RETIRED = re.compile("ath" + "ena", re.IGNORECASE)
SUFFIXES = {".py", ".yaml", ".yml", ".json", ".toml"}
SKIP = {"web", "node_modules", "__pycache__", ".venv", "data", "evidence", ".pytest_cache", ".vscode", ".codex"}


def _files():
    for path in CORE.rglob("*"):
        rel = path.relative_to(CORE)
        if any(part in SKIP for part in rel.parts[:-1]) or not path.is_file():
            continue
        yield rel, path


def test_no_file_or_folder_carries_the_retired_name():
    assert [str(rel) for rel, _ in _files() if RETIRED.search(str(rel))] == []


def test_no_python_or_config_text_carries_the_retired_name():
    found = []
    for rel, path in _files():
        if path.suffix not in SUFFIXES:
            continue
        for number, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            if RETIRED.search(line):
                found.append(f"{rel}:{number} {line.strip()[:120]}")
    assert found == []

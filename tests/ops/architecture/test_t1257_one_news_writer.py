"""T-1257 (lead decision 1 Nov 2026): the AI app is the one news writer. The writer switch MARKETMIND_NEWS_WRITER, the
host's news-writer setting (Run-Docker.ps1 -NewsWriter, local-data news-writer) and the server's old collector are
deleted, so no code may read or set them again: a second writer would mean two sources of the same news.

Scanned: the Python of core/ (not core/web) and ai/src as code (docstrings and comments are prose, never read), and
deploy/ and scripts/ (PowerShell, shell, YAML, Python) with comments removed. Tests and docs are not scanned. The
owners file still names the AI app the news owner and the server a STALE reader (moved here from the deleted T-1159
switch test). Never weaken this guard to pass: a new writer needs an owner decision, not a switch."""
from __future__ import annotations

import ast
import re
import sys

import yaml

from .index import ROOT
from .source_scan import code_lines

SWITCH = re.compile(r"MARKETMIND_NEWS_WRITER|\bNewsWriter\b|news-writer")
PYTHON_SCOPE = ("core", "ai/src")
TEXT_SCOPE = ("deploy", "scripts")
TEXT_SUFFIXES = {".ps1", ".psm1", ".sh", ".yaml", ".yml", ".py", ".conf", ".json", ".cjs", ".js"}
SKIP = ("/tests/", "/node_modules/", "/.next/", "/web/", "__pycache__")


def _skipped(rel: str) -> bool:
    name = rel.rsplit("/", 1)[-1]
    return any(part in f"/{rel}" for part in SKIP) or name.startswith("test_") or name == "conftest.py"


def _python_hits(rel: str, text: str) -> list[str]:
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return [f"{rel}:{n}: {line.strip()[:100]}" for n, line in code_lines(rel, text, "python") if SWITCH.search(line)]
    prose = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant):
            prose.add(id(node.value))   # docstrings and bare string statements
    return [f"{rel}:{node.lineno}: {node.value[:100]!r}" for node in ast.walk(tree)
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in prose
            and SWITCH.search(node.value)]


def scan() -> list[str]:
    hits = []
    for top in PYTHON_SCOPE:
        for path in sorted((ROOT / top).rglob("*.py")):
            rel = path.relative_to(ROOT).as_posix()
            if not _skipped(rel):
                hits += _python_hits(rel, path.read_text(encoding="utf-8", errors="replace"))
    for top in TEXT_SCOPE:
        for path in sorted((ROOT / top).rglob("*")):
            rel = path.relative_to(ROOT).as_posix()
            if not path.is_file() or path.suffix not in TEXT_SUFFIXES or _skipped(rel):
                continue
            text = path.read_text(encoding="utf-8", errors="replace")
            if path.suffix == ".py":
                hits += _python_hits(rel, text)
            else:
                hits += [f"{rel}:{n}: {line.strip()[:100]}" for n, line in code_lines(path, text) if SWITCH.search(line)]
    return hits


def test_no_code_reads_or_sets_the_news_writer_switch():
    hits = scan()
    assert not hits, ("The news writer switch is deleted (T-1257: the AI app is the one news writer); "
                      "remove these reads or settings:\n" + "\n".join(hits))


def test_the_scan_sees_the_switch_in_code_but_not_in_prose(tmp_path, monkeypatch):
    (tmp_path / "core" / "x").mkdir(parents=True)
    (tmp_path / "core" / "x" / "a.py").write_text(
        '"""MARKETMIND_NEWS_WRITER was the switch (prose)."""\nimport os\n# MARKETMIND_NEWS_WRITER in a comment\n'
        'WRITER = os.environ.get("MARKETMIND_NEWS_WRITER", "")\n', encoding="utf-8")
    (tmp_path / "deploy").mkdir()
    (tmp_path / "deploy" / "b.ps1").write_text("# -NewsWriter was here\n$env:MARKETMIND_NEWS_WRITER = 'aiad'\n",
                                               encoding="utf-8")
    (tmp_path / "deploy" / "c.yaml").write_text("x:\n  MARKETMIND_NEWS_WRITER: aiad\n", encoding="utf-8")
    (tmp_path / "scripts").mkdir()
    monkeypatch.setattr(sys.modules[__name__], "ROOT", tmp_path)
    hits = scan()
    assert [h.split(":")[0] for h in hits] == ["core/x/a.py", "deploy/b.ps1", "deploy/c.yaml"], hits


def test_owners_file_names_the_ai_app_the_news_owner_and_the_server_a_reader():
    owners = yaml.safe_load((ROOT / "docs" / "architecture" / "owners.yaml").read_text(encoding="utf-8"))
    news = next(d for d in owners["domains"] if d["id"] == "news")
    assert news["owner"]["service"] == "ai" and news["writers"] == ["ai/src/aiad/news/"]
    assert "server" in news["readers"] and "STALE" in news["readers"]
    assert "MARKETMIND_NEWS_WRITER" not in yaml.safe_dump(news)

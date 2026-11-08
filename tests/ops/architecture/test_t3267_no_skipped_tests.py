"""T-3267 (owner, 8 Nov 2026: "Dead code must be removed along with its test cases and no skipped test must be kept"):
no test in the repository may skip, expect a failure or wait as a todo. An environment test runs on the gate runner that
has the environment (WSL pytest, the Windows script lane, Vitest, Playwright); a case that does not apply is not
generated; a test nothing can run is deleted with the code it covered.

Fails on the old code: 72 skip markers in 40+ files (pytest skip / skipif / importorskip, it / describe / test .skip,
xit) and 14 more under ai/. Walks core/, ai/, tests/, scripts/ and deploy/ (no node_modules, dot folders or the
generated docker context)."""
from __future__ import annotations

import os
import re
from pathlib import Path

from .index import ROOT

TOP = ("core", "ai", "tests", "scripts", "deploy")
NOT_SOURCE = {"node_modules", "__pycache__", "venv", "site-packages", "local-data"}
GENERATED = {"deploy/docker/.docker-context"}
SUFFIXES = {".py", ".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs"}
# spelled in pieces so this file does not match itself
_PY = ["pytest" r"\.mark\.(skip|skipif|xfail)\b", "pytest" r"\.(skip|xfail|importorskip)\(", "unittest" r"\.skip",
       r"\bSkip" r"Test\b", r"\bskip" r"Unless\b"]
_JS = [r"\b(it|test|describe|suite|bench)\.(skip|todo|fixme|skipIf|runIf)\b", r"\bx(it|describe|test)\(",
       r"\bthis\.skip\(\)"]
MARKER = re.compile("|".join(_PY + _JS))


def markers(text: str) -> list[tuple[int, str]]:
    return [(n, line.strip()) for n, line in enumerate(text.splitlines(), 1) if MARKER.search(line)]


def _files(root: Path):
    for top in TOP:
        for folder, dirs, names in os.walk(root / top):
            rel = Path(folder).relative_to(root).as_posix()
            dirs[:] = [d for d in dirs if not d.startswith(".") and d not in NOT_SOURCE and f"{rel}/{d}" not in GENERATED]
            for name in names:
                if Path(name).suffix in SUFFIXES:
                    yield f"{rel}/{name}"


def test_the_scanner_finds_every_kind_of_skip():
    for line in ("@pytest.mark" ".skip(reason='x')", "@pytest.mark" ".skipif(True, reason='x')", "pytest" ".skip('x')",
                 "pa = pytest" ".importorskip('pyarrow')", "@pytest.mark" ".xfail", "@unittest" ".skip('x')",
                 "raise unittest.Skip" "Test('x')", "it" ".skip('x', () => {})", "describe" ".skip('x', () => {})",
                 "test" ".skip(true, 'x')", "test" ".fixme('x')", "it" ".todo('x')", "it" ".skipIf(cond)('x', f)",
                 "x" "it('x', () => {})", "x" "describe('x', () => {})"):
        assert markers(line), line
    for line in ("skipped = 0", "warnings, skipped = ee.evaluate_detailed(row)", "className={styles.skip}",
                 "-k 'not skip'", "SUMMARY_KEYS = ('skipped', 'xfailed')", "pytest.mark.timing"):
        assert not markers(line), line


def test_no_skip_marker_anywhere_in_the_repository():
    found = []
    for rel in _files(ROOT):
        try:
            text = (ROOT / rel).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        found += [f"{rel}:{n}: {line}" for n, line in markers(text)]
    assert not found, ("a skipped test (T-3267: run it on the runner with its environment, do not generate a case that "
                       "does not apply, or delete it with the dead code):\n" + "\n".join(found))

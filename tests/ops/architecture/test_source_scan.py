"""T-1706 / T-1704 / T-1709: the one source-scanning helper (source_scan.py) the text guards and the gate read.

code_lines() drops comments per language and blanks ticket ids, so the line-regex guards keep their rules and lose two
false-positive sources (24 Oct 2026: "T-1530" in a script comment matched test_t360's `\\b1530\\b`)."""
from __future__ import annotations

import re

from .source_scan import (code_lines, has_timing_marker, language, manifest_entries, repo_walks, repo_wide,
                          uses_code_index, wall_clock_upper_bounds)

T360_OPS = re.compile(r"[\"']15:30[\"']|15:30:00|\b1530\b|\(15, ?30\)")


def _code(text: str, name: str) -> dict[int, str]:
    return dict(code_lines(name, text=text))


def test_a_ticket_id_in_a_comment_or_a_string_is_not_the_literal_1530():
    sh = '#!/bin/bash\n# T-1530: one set per concept\necho "T-1530 done"   # see T-1530\nclose=1530\n'
    hits = [n for n, code in code_lines("x.sh", text=sh) if T360_OPS.search(code)]
    assert hits == [4]                                   # only the real literal; the old line scan flagged 2, 3 and 4
    assert [n for n, line in enumerate(sh.splitlines(), 1) if T360_OPS.search(line)] == [2, 3, 4]


def test_python_comments_go_and_strings_stay():
    py = 'x = "15:30"  # the close\n# time(15, 30) in prose\ns = "a # not a comment"\n"""doc (15, 30)"""\n'
    code = _code(py, "m.py")
    assert code[1].rstrip() == 'x = "15:30"' and 2 not in code
    assert code[3] == 's = "a # not a comment"' and "(15, 30)" in code[4]


def test_invalid_python_falls_back_to_the_hash_rule():
    assert _code('def broken(:\n  x = 1  # c\n', "bad.py")[2].rstrip() == "  x = 1"


def test_shell_hash_rules_keep_quotes_parameter_lengths_and_inline_hashes():
    sh = 'n=${#arr[@]}  # count\necho "a # b" \'c # d\'\nurl=http://h/#frag\n  # whole line\n'
    code = _code(sh, "s.sh")
    assert code[1].rstrip() == "n=${#arr[@]}"
    assert code[2] == "echo \"a # b\" 'c # d'"
    assert code[3] == "url=http://h/#frag" and 4 not in code


def test_powershell_block_comments_span_lines():
    ps = '<#\n.SYNOPSIS\n  127.0.0.1:4000\n#>\n$a = 1 # trailing\n$b = "x # y" <# inline #> + 2\n'
    code = _code(ps, "m.ps1")
    assert sorted(code) == [5, 6]
    assert code[5].rstrip() == "$a = 1" and code[6].replace(" ", "") == '$b="x#y"+2'


def test_javascript_line_block_and_template_comments():
    js = ("const a = '//not'; // gone\n/* block\n still */ const b = 2;\nconst t = `line\n// inside template`;\n"
          " * stray\nconst u = \"http://x/monitor\";\n")
    code = _code(js, "m.js")
    assert code[1].rstrip() == "const a = '//not';"
    assert 2 not in code and code[3].strip() == "const b = 2;"
    assert "// inside template" in code[5]
    assert code[7] == 'const u = "http://x/monitor";'


def test_unknown_languages_only_blank_ids():
    assert language("README.md") == "text" and _code("T-12 and # kept\n", "README.md")[1] == "     and # kept"
    assert language("Dockerfile.web") == "hash" and language("a.cjs") == "slash" and language("b.PS1") == "powershell"


def test_timing_marker_forms():
    assert has_timing_marker("import pytest\npytestmark = pytest.mark.timing\n")
    assert has_timing_marker("import pytest\npytestmark = [pytest.mark.asyncio, pytest.mark.timing]\n")
    assert not has_timing_marker("import pytest\n# pytestmark = pytest.mark.timing\n")
    assert not has_timing_marker("import pytest\n@pytest.mark.timing\ndef test_x():\n    pass\n")   # module level only
    assert not has_timing_marker("def broken(:\n")


def test_wall_clock_upper_bounds_are_found_and_lower_bounds_are_not():
    src = (
        "import time\n"
        "def test_a():\n    t0 = time.monotonic()\n    took = time.monotonic() - t0\n    assert took < 1.0\n"
        "def test_b():\n    started = time.perf_counter()\n    assert time.perf_counter() - started < 0.1\n"
        "def test_c():\n    t0 = time.time()\n    ms = (time.time() - t0) * 1000\n    assert 50 > ms\n"
        "def test_d():\n    t0 = time.monotonic()\n    waited = time.monotonic() - t0\n    assert waited >= 0.5\n"
        "def test_e():\n    assert len([1]) < 3\n"
    )
    assert wall_clock_upper_bounds(src) == [5, 8, 12]


def test_repo_walks_and_code_index_users():
    walk = ("from pathlib import Path\nimport os\nROOT = Path(__file__).resolve().parents[2]\nCORE = ROOT / 'core'\n"
            "def test_a():\n    list(CORE.rglob('*.py'))\n"
            "def test_b(tmp_path):\n    list(tmp_path.rglob('*.py'))\n"
            "def test_c():\n    for d, _, f in os.walk(ROOT):\n        pass\n"
            "def test_d():\n    list(ROOT.glob('scripts/one.sh'))\n"
            "def test_e():\n    for p in ('a/*.py', 'b/*.sh'):\n        list(ROOT.glob(p))\n")
    assert repo_walks(walk) == [6, 10, 16]
    assert uses_code_index("from architecture.index import ROOT, index\n")
    assert uses_code_index("from .index import build\n") and not uses_code_index("from orchestrator import index\n")
    assert repo_wide("from .index import build\n") and not repo_wide("x = 1\n")


def test_manifest_entries_resolve_files_dirs_and_patterns(tmp_path):
    (tmp_path / "tests" / "ops").mkdir(parents=True)
    for name in ("test_a.py", "test_b_long.py"):
        (tmp_path / "tests" / "ops" / name).write_text("", encoding="utf-8")
    (tmp_path / "tests" / "guards.txt").write_text(
        "# header\ntests/ops/test_a.py   # why\n\ntests/ops/test_b_*.py\ntests/ops\nmissing.py\n../up.py\n",
        encoding="utf-8")
    entries, errors = manifest_entries(tmp_path)
    assert entries == ["tests/ops/test_a.py", "tests/ops/test_b_long.py", "tests/ops"]
    assert errors == ["missing.py: matches nothing", "../up.py: must be repo-relative"]

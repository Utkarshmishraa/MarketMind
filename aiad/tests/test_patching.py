import json

import pytest

from aiad.core.patching import (
    apply_edits,
    check_syntax,
    parse_proposal,
    sha256,
    unified_diff,
)

SRC = {"calc.py": "def add(a, b):\n    return a - b\n", "other.py": "x = 1\n"}


def proposal(*edits, explanation="fix"):
    return json.dumps({"explanation": explanation, "edits": list(edits)})


def edit(old="return a - b", new="return a + b", path="calc.py"):
    return {"path": path, "old": old, "new": new}


def test_parse_accepts_plain_and_fenced_json():
    for text in (proposal(edit()), "```json\n" + proposal(edit()) + "\n```"):
        p, errs = parse_proposal(text)
        assert errs == [] and p.edits[0].path == "calc.py"


@pytest.mark.parametrize(
    ("text", "needle"),
    [
        ("sure, here is the fix", "not valid JSON"),
        ("[1, 2]", "JSON object"),
        ('{"edits": []}', "edits"),
        ('{"edits": [{"path": "a.py", "old": "", "new": "x"}]}', "old"),
        ('{"edits": [{"path": "a.py", "old": "x"}]}', "new"),
        ('{"explanation": 5, "edits": [{"path": "a.py", "old": "x", "new": "y"}]}', "explanation"),
    ],
)
def test_parse_rejects_malformed_proposals_with_actionable_errors(text, needle):
    p, errs = parse_proposal(text)
    assert p is None and needle in errs[0]


def test_apply_exact_single_match_and_original_untouched():
    p, _ = parse_proposal(proposal(edit()))
    new, errs = apply_edits(SRC, p)
    assert errs == [] and new["calc.py"].endswith("return a + b\n")
    assert SRC["calc.py"].endswith("return a - b\n")  # input mapping not mutated


def test_apply_rejects_missing_old_text_and_unknown_path():
    p, _ = parse_proposal(proposal(edit(old="return a * b"), edit(path="secrets.py")))
    _, errs = apply_edits(SRC, p)
    assert any("was not found" in e for e in errs)
    assert any("not one of the provided files" in e for e in errs)


def test_apply_rejects_ambiguous_match():
    src = {"a.py": "x = 1\nx = 1\n"}
    p, _ = parse_proposal(proposal({"path": "a.py", "old": "x = 1", "new": "x = 2"}))
    _, errs = apply_edits(src, p)
    assert "matches 2 places" in errs[0]


def test_apply_rejects_noop_edits():
    p, _ = parse_proposal(proposal(edit(old="return a - b", new="return a - b")))
    assert "identical" in apply_edits(SRC, p)[1][0]


def test_edits_apply_sequentially_on_updated_text():
    p, _ = parse_proposal(proposal(
        {"path": "calc.py", "old": "a - b", "new": "a + b"},
        {"path": "calc.py", "old": "a + b", "new": "b + a"},
    ))
    new, errs = apply_edits(SRC, p)
    assert errs == [] and "b + a" in new["calc.py"]


def test_syntax_check_catches_broken_python_and_json_only_for_changed_files():
    bad = {"calc.py": "def add(:\n", "d.json": "{", "ok.py": "x = (\n"}
    errs = check_syntax(bad, {"calc.py", "d.json"})
    assert any("calc.py" in e and "syntax error" in e for e in errs)
    assert any("d.json" in e for e in errs)
    assert not any("ok.py" in e for e in errs)  # unchanged files are not judged


def test_unified_diff_only_lists_changed_files():
    p, _ = parse_proposal(proposal(edit()))
    new, _ = apply_edits(SRC, p)
    d = unified_diff(SRC, new)
    assert "--- a/calc.py" in d and "+    return a + b" in d and "other.py" not in d


def test_sha256_stable():
    assert sha256("a") == sha256("a") != sha256("b")


def test_crlf_files_accept_lf_edits_and_keep_crlf():
    src = {"a.py": "def f():\r\n    x = 1\r\n    return x\r\n"}
    p, _ = parse_proposal(proposal({
        "path": "a.py", "old": "    x = 1\n    return x", "new": "    x = 2\n    return x"}))
    new, errs = apply_edits(src, p)
    assert errs == [] and new["a.py"] == "def f():\r\n    x = 2\r\n    return x\r\n"
    assert "\n" not in new["a.py"].replace("\r\n", "")  # no bare LF introduced


def test_mixed_line_endings_are_matched_exactly():
    src = {"a.py": "a = 1\r\nb = 2\nc = 3\r\n"}
    p, _ = parse_proposal(proposal({"path": "a.py", "old": "a = 1\nb = 2", "new": "a = 9\nb = 2"}))
    _, errs = apply_edits(src, p)
    assert "was not found" in errs[0]  # no guessing on ambiguous files


def test_lf_files_stay_exact_and_reject_crlf_in_old():
    src = {"a.py": "a = 1\nb = 2\n"}
    p, _ = parse_proposal(proposal({"path": "a.py", "old": "a = 1\r\nb = 2", "new": "a = 5\nb = 2"}))
    _, errs = apply_edits(src, p)
    assert "was not found" in errs[0]  # LF files are never normalized; exact match only

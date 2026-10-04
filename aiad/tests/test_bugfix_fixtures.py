"""The bug-fix fixtures are only a fair oracle if each really fails before the fix and passes after."""
from pathlib import Path

import pytest

from aiad.core.bugfix_trial import load_case, run_fixture_tests

FIXTURES = Path(__file__).parent / "fixtures"
ROOTS = [FIXTURES / "bugfix", FIXTURES / "bugfix_hard"]
CASES = sorted((root.name, p.name) for root in ROOTS for p in root.iterdir() if p.is_dir())

# Reference fixes, written by hand: (file, old text, new text). They exist to prove the tests can
# pass, not as hints for the model. A case may need several edits.
REFERENCE = {
    "sumton": [("mathx.py", "range(n)", "range(n + 1)")],
    "palindrome": [("textutil.py", 'cleaned = "".join(ch for ch in text if ch.isalnum())',
                    'cleaned = "".join(ch.lower() for ch in text if ch.isalnum())')],
    "chunks": [("listutil.py", "range(0, len(items) - size + 1, size)", "range(0, len(items), size)")],
    "dedupe": [("seqs.py", "return list(set(items))", "return list(dict.fromkeys(items))")],
    "clamp": [("numeric.py", "return high\n    if value > high:\n        return low",
               "return low\n    if value > high:\n        return high")],
    "multifile": [("discount.py", "amount * pct / 10", "amount * pct / 100")],
    "misleading": [("stats.py", "return sum(values) // len(values)", "return sum(values) / len(values)")],
    "twobugs": [
        ("workdays.py", "range((end - start).days)", "range((end - start).days + 1)"),
        ("workdays.py", "day.weekday() < 6", "day.weekday() < 5"),
    ],
    "largefile": [("textlib.py", '"m": 6,', '"m": 60,')],
}


def test_every_fixture_has_a_reference_fix():
    assert {name for _, name in CASES} == set(REFERENCE)


@pytest.mark.parametrize(("suite", "case"), CASES)
def test_fixture_fails_before_and_passes_after_reference_fix(suite, case):
    task, files = load_case(FIXTURES / suite / case)
    assert task
    before = run_fixture_tests(files)
    assert before and "still fail" in before[0], "the buggy fixture must fail its tests"
    fixed = dict(files)
    for path, old, new in REFERENCE[case]:
        assert fixed[path].count(old) == 1, f"{case}: reference edit must match exactly once"
        fixed[path] = fixed[path].replace(old, new)
    assert run_fixture_tests(fixed) == [], "the reference fix must make the tests pass"


def test_hard_fixtures_exercise_what_they_claim():
    _, multi = load_case(FIXTURES / "bugfix_hard" / "multifile")
    task, _ = load_case(FIXTURES / "bugfix_hard" / "multifile")
    assert "apply_discount" not in task and "discount.py" not in task  # the task never names the buggy code
    assert len([p for p in multi if not p.startswith("test_")]) >= 2
    _, large = load_case(FIXTURES / "bugfix_hard" / "largefile")
    assert len(large["textlib.py"]) > 7000  # bigger than the context budget, so it must be windowed
    task, mis = load_case(FIXTURES / "bugfix_hard" / "misleading")
    assert "formatting" in task and "{mean(values):.1f}" in mis["report.py"]  # the symptom blames the wrong place

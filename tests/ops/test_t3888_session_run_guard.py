"""T-3888 (17 Nov 2026 ~12:50 IST): an agent's test loop lost its path variable on the way through wsl.exe and pytest
started the whole core suite in market hours, on the VM the live stack runs in. `scripts\\mm.ps1` refuses its heavy
commands in the session hold; a bare pytest had no rule. Now a pytest run of a whole suite is refused inside the hold
before anything is collected (scripts/session_run_guard.py), unless it holds a heavy-run slot.

Temp folders and a fixed hold answer: no clock is read and nothing runs. Old code: no guard at all."""
from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("session_run_guard_t3888", ROOT / "scripts" / "session_run_guard.py")
guard = importlib.util.module_from_spec(spec)
spec.loader.exec_module(guard)

HELD = {"held": True, "start": "08:15", "end": "15:45", "day": "2026-11-17"}
OFF = {"held": False, "start": "08:15", "end": "15:45", "day": "2026-11-17"}


def suite(tmp_path: Path, files: int = 50) -> Path:
    core = tmp_path / "core"
    for n in range(files):
        test = core / f"pkg{n % 5}" / "tests" / f"test_thing_{n}.py"
        test.parent.mkdir(parents=True, exist_ok=True)
        test.write_text("def test_x():\n    pass\n", encoding="utf-8")
    (core / "pkg0" / "module.py").write_text("X = 1\n", encoding="utf-8")
    return core


def test_a_pytest_with_no_test_path_is_refused_inside_the_session_hold(tmp_path):
    core = suite(tmp_path)
    why = guard.refusal(["-q", "-p", "no:cacheprovider"], core, {}, HELD)       # 17 Nov: the path variable was empty
    assert why == ("refused: no test path was given, so every test under this folder would run (more than 40 test "
                   "files) inside the session hold (08:15-15:45 IST on 2026-11-17): the live stack runs on this "
                   "machine. Name the test files of your change, or use scripts\\mm.ps1 guards / impact (they wait "
                   "for a heavy-run slot and run at low priority). No override.")
    assert guard.refusal(["-q", "-p", "no:cacheprovider"], core, {}, OFF) == "", "outside the hold nothing is refused"


def test_a_whole_folder_is_refused_and_named_test_files_always_run(tmp_path):
    core = suite(tmp_path)
    assert "the folders named hold a whole suite" in guard.refusal(["-q", "."], core, {}, HELD)
    assert "the folders named hold a whole suite" in guard.refusal(["pkg0/tests", "pkg1/tests", "pkg2/tests", "pkg3/tests", "pkg4/tests"], core, {}, HELD)
    assert guard.refusal(["pkg0/tests"], core, {}, HELD) == "", "one small folder (10 files) is a targeted run"
    assert guard.refusal(["pkg0/tests/test_thing_0.py::test_x", "pkg1/tests/test_thing_1.py"], core, {}, HELD) == ""
    # an option's value is never read as a test path: -k names no file, --rootdir names the folder but is no test path
    assert guard.refusal(["-k", "pkg0", "--rootdir", ".", "pkg0/tests/test_thing_0.py"], core, {}, HELD) == ""
    assert guard.refusal(["-k", "pkg0", "--rootdir", "."], core, {}, HELD) != ""


def test_a_runner_that_holds_a_heavy_run_slot_and_a_worker_of_a_run_already_asked_are_let_through(tmp_path):
    core = suite(tmp_path)
    assert guard.refusal([], core, {"MM_HEAVY_SLOT_HELD": "1"}, HELD) == ""      # mm guards, mm impact, the gate
    assert guard.refusal([], core, {"PYTEST_XDIST_WORKER": "gw0"}, HELD) == ""
    assert guard.refusal([], core, {"MM_HEAVY_SLOT_HELD": "0"}, HELD) != ""
    heavy = (ROOT / "scripts" / "heavy-run.sh").read_text(encoding="utf-8")
    assert "export MM_HEAVY_SLOT_HELD=1" in heavy, "the slot's own mark"


def test_an_unreadable_hold_rule_refuses_nothing_and_a_small_folder_needs_no_path(tmp_path):
    core = suite(tmp_path)
    assert guard.refusal([], core, {}, None) == ""
    few = suite(tmp_path / "few", files=3)
    assert guard.refusal([], few, {}, HELD) == ""


def test_the_process_ends_with_the_line_before_anything_is_collected(tmp_path):
    core = suite(tmp_path)
    code = ("import importlib.util, sys\n"
            f"spec = importlib.util.spec_from_file_location('g', r'{ROOT / 'scripts' / 'session_run_guard.py'}')\n"
            "g = importlib.util.module_from_spec(spec); spec.loader.exec_module(g)\n"
            "g.session_hold = lambda now=None: {'held': True, 'start': '08:15', 'end': '15:45', 'day': '2026-11-17'}\n"
            "g.check(sys.argv[1:])\nprint('collected')\n")
    run = subprocess.run([sys.executable, "-c", code, "-q"], cwd=core, capture_output=True, text=True,
                         env={"PATH": "", "SYSTEMROOT": __import__("os").environ.get("SYSTEMROOT", "")})
    assert run.returncode == 4 and run.stderr.startswith("refused: no test path was given") and "collected" not in run.stdout
    named = subprocess.run([sys.executable, "-c", code, "pkg0/tests/test_thing_0.py"], cwd=core, capture_output=True,
                           text=True, env={"PATH": "", "SYSTEMROOT": __import__("os").environ.get("SYSTEMROOT", "")})
    assert named.returncode == 0 and "collected" in named.stdout


def test_both_core_suites_and_the_ops_suite_ask_the_one_rule():
    ops = (ROOT / "tests" / "ops" / "conftest.py").read_text(encoding="utf-8")
    assert 'scripts" / "session_run_guard.py"' in ops and "session_run_guard.check()" in ops
    setup = (ROOT / "core" / "shared" / "observability" / "tests" / "service_token_setup.py").read_text(encoding="utf-8")
    assert '"scripts" / "session_run_guard.py"' in setup and "_session_run_guard.check()" in setup
    for conftest in ("core/conftest.py", "core/broker/tests/conftest.py"):
        assert "service_token_setup" in (ROOT / conftest).read_text(encoding="utf-8"), conftest
    hold = guard.session_hold()
    assert hold is None or isinstance(hold.get("held"), bool)   # the real rule answers (or is unreadable): never raises

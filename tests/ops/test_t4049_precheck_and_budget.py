"""T-4049 (owner 17 Nov 2026: "gate is always failing check and fix it should be caught before hand").

1. `scripts/mm.ps1 impact` runs the release gate's own runner (impact-gate.sh) on a branch head before the gate.
2. The selection picks the client unit tests that read a changed file by path or list its folder by kind (t2357 and
   t3663 read every stylesheet; a CSS change did not select them).
3. A hung pytest test fails BY NAME after the per-test limit instead of holding the gate (16 minutes on 17 Nov).
4. A time budget fails when the code got slower, not when the machine is busy (scripts/lane_budget.py): three pushes
   and several guard runs failed under a backtest rebuild's load that day.
"""
from __future__ import annotations

import contextlib
import importlib.util
import os
import subprocess
import sys
import time
from pathlib import Path, PurePosixPath

import pytest

pytestmark = pytest.mark.timing   # T-1709: real time limits and a real loaded machine below

ROOT = Path(__file__).resolve().parents[2]


def _load(name: str, rel: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


hp = _load("hotfix_plan_t4049", "scripts/hotfix_plan.py")
lb = _load("lane_budget_t4049", "scripts/lane_budget.py")

# ---------------------------------------------------------------- 2. path-read tests are selected
WEB_TREE = {
    "core/web/app/globals.css": ".fit-grid { display: grid }\n",
    "core/web/components/trades/Trades.module.css": ".name { min-width: 0 }\n",
    "core/web/components/trades/Trades.jsx": "import s from './Trades.module.css';\nexport default () => null;\n",
    "core/web/components/ui/Lonely.module.css": ".x { color: red }\n",
    "core/web/app/layout.jsx": "import './globals.css';\nexport default () => null;\n",
    "core/config/ui/layout.json": '{"header": []}\n',
    # reaches globals.css through the import graph
    "core/web/tests/layout.test.jsx": "import Layout from '../app/layout';\n",
    # reads a stylesheet by path (t2357): the graph already reached another test, it must still run
    "core/web/tests/card-grid.test.jsx": "const read = rel => readFileSync(path.join(WEB, rel));\nread('app/globals.css');\n",
    # lists every stylesheet (t3663): names no file
    "core/web/tests/page-packing.test.js": "const walk = d => fs.readdirSync(d).filter(f => f.endsWith('.module.css'));\n",
    # lists every script file, never a stylesheet
    "core/web/tests/retired-name.test.js": "const files = fs.readdirSync(dir).filter(f => /\\.(jsx?|tsx?)$/.test(f));\n",
    # reads a config file outside core/web by path
    "core/web/tests/ui-tokens.test.js": "readFileSync(path.resolve(WEB, '../config/ui/layout.json'));\n",
    "core/web/tests/unrelated.test.js": "expect(1).toBe(1);\n",
    "tests/impact-always.txt": "",
}


def _impact(changed):
    def read(p):
        return WEB_TREE.get(p, "")

    def listdir(prefix, suffixes):
        return sorted(f for f in WEB_TREE if f.startswith(prefix) and PurePosixPath(f).suffix in suffixes)
    return hp.impact(changed, read, listdir, "", ())


def test_a_stylesheet_change_selects_the_tests_that_read_it_by_path_and_the_folder_walkers():
    r = _impact(["core/web/app/globals.css"])
    assert {"tests/layout.test.jsx", "tests/card-grid.test.jsx", "tests/page-packing.test.js"} <= set(r["vitest"])
    assert "tests/retired-name.test.js" not in r["vitest"]   # lists script files only
    assert "tests/unrelated.test.js" not in r["vitest"] and not r["vitest_all"]


def test_a_script_change_selects_the_script_walkers_not_the_stylesheet_walkers():
    r = _impact(["core/web/components/trades/Trades.jsx"])
    assert "tests/retired-name.test.js" in r["vitest"]
    assert "tests/page-packing.test.js" not in r["vitest"]


def test_a_config_file_outside_the_client_selects_the_unit_tests_naming_it():
    r = _impact(["core/config/ui/layout.json"])
    assert r["vitest"] == ["tests/ui-tokens.test.js"]


def test_a_stylesheet_nothing_imports_or_names_still_runs_every_vitest_file():
    # the fail-safe is unchanged: a walker covering it does not make it "reached"
    r = _impact(["core/web/components/ui/Lonely.module.css"])
    assert r["vitest_all"] and "tests/page-packing.test.js" in r["vitest"]


def test_the_real_walkers_of_17_nov_are_selected_by_a_stylesheet_change():
    def read(p):
        return (ROOT / p).read_text(encoding="utf-8", errors="replace")

    for name in ("t2357-card-grid.test.jsx", "t3663-page-packing.test.js"):
        assert hp.walks_kind(read(f"core/web/tests/{name}"), "core/web/components/ideas/Any.module.css"), name


# ---------------------------------------------------------------- 3. a hung test is named
PLUGINS = ROOT / "scripts" / "pytest_plugins"


def _run_pytest(tmp_path, body: str, limit: str, grace: str = "30"):
    (tmp_path / "test_hang.py").write_text(body, encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("PYTEST_", "GIT_"))}
    env.update(PYTHONPATH=str(PLUGINS), MM_TEST_TIMEOUT_S=limit, MM_TEST_TIMEOUT_GRACE_S=grace)
    started = time.monotonic()
    run = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-p", "mm_test_timeout",
                          "--rootdir", str(tmp_path), str(tmp_path / "test_hang.py")],
                         cwd=tmp_path, env=env, capture_output=True, text=True, timeout=120)
    return run, time.monotonic() - started


def test_a_hung_test_fails_by_name_after_the_limit_and_the_others_still_run(tmp_path):
    body = ("import threading, time\n"
            "def test_quick():\n    assert True\n"
            "def test_hangs():\n    threading.Event().wait()\n"
            "def test_after():\n    assert True\n")
    run, took = _run_pytest(tmp_path, body, "2")
    out = run.stdout + run.stderr
    assert run.returncode == 1, out
    assert "TIMEOUT: test_hang.py::test_hangs ran over 2 s" in out, out
    assert "2 passed" in out and "1 failed" in out, out
    assert took < 60, took


def test_a_test_that_cannot_be_interrupted_still_ends_the_run_with_its_name(tmp_path):
    body = ("import signal, time\n"
            "def test_blocked():\n    signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGALRM})\n    time.sleep(60)\n")
    run, took = _run_pytest(tmp_path, body, "1", grace="1")
    out = run.stdout + run.stderr
    assert run.returncode != 0, out
    assert "TIMEOUT: test_hang.py::test_blocked did not stop" in out, out
    assert took < 30, took


def test_no_limit_set_means_no_limit(tmp_path):
    run, _ = _run_pytest(tmp_path, "import time\ndef test_a():\n    time.sleep(1.5)\n", "0")
    assert run.returncode == 0, run.stdout + run.stderr


def test_the_gate_runs_every_pytest_suite_with_the_limit():
    gate = (ROOT / "scripts" / "impact-gate.sh").read_text(encoding="utf-8")
    start = gate.index("pycmd() {")
    fn = gate[start:gate.index("\n}\n", start) + 3]
    assert 'TEST_TIMEOUT_S="$(source "$RUNNER/scripts/heavy-run.sh" && heavy_test_timeout)"' in gate
    for suite in ("core", "ai"):
        script = (f"set -u; unset PYTHONPATH; S=/s; MIA_PY=mia; AIAD_PY=aiad; RUNNER={ROOT.as_posix()}; TEST_TIMEOUT_S=300\n{fn}"
                  f'pycmd {suite}; printf "%s\\n" "${{CMD[@]}}"\n')
        out = subprocess.run(["bash", "-c", script], capture_output=True, text=True, check=True).stdout.splitlines()
        assert out[:2] == ["env", "MM_TEST_TIMEOUT_S=300"] and out[-4:-2] == ["-p", "mm_test_timeout"], out
        assert any(x.startswith("PYTHONPATH=") and x.endswith("/scripts/pytest_plugins") for x in out), out
        assert (["aiad"] if suite == "ai" else ["mia"]) == [x for x in out if x in ("mia", "aiad")]
    assert "testTimeout" in (ROOT / "core" / "web" / "vitest.config.js").read_text(encoding="utf-8")


# ---------------------------------------------------------------- 4. a busy machine is not a slow lane
def test_the_rule_fails_a_slow_lane_and_passes_a_busy_machine():
    assert lb.judge("lane", 40, 60, 1.0)[0]
    ok, line = lb.judge("lane", 90, 60, 1.0)               # slower code on a machine at rest
    assert not ok and line.startswith("[FAIL] lane") and "at rest" in line
    ok, line = lb.judge("lane", 90, 60, 2.0)               # the same 45 s lane while the machine is 2x slower
    assert ok and "2.0x slower" in line
    assert not lb.judge("lane", 150, 60, 2.0)[0]          # slower code AND a busy machine
    assert not lb.judge("lane", 300, 60, 50.0)[0]         # the cap: past 4x the budget fails however busy


def test_the_at_rest_record_is_the_fastest_calibration(tmp_path):
    cache = tmp_path / "cal.json"
    assert lb.slowdown(0.5, "k", cache) == (1.0, 0.5)     # no record: strict
    assert lb.slowdown(1.0, "k", cache) == (2.0, 0.5)
    assert lb.slowdown(0.4, "k", cache) == (1.0, 0.4)
    assert lb.slowdown(0.8, "k", cache) == (2.0, 0.4)


def _hogs(n: int):
    return [subprocess.Popen([sys.executable, "-I", "-c", "while True: pass"]) for _ in range(n)]


@contextlib.contextmanager
def _own_cpus(n: int):
    """This test's processes (the calibrations, the lane, the hogs: children inherit it) on ``n`` CPUs of their own.
    Nightly 18 Nov (d04759cc): with a hog on EVERY CPU of the VM (20 at night) the load on the lane was whatever the
    three other timing files running beside it left over, it changed between the two calibrations and the lane itself,
    and the lane was judged 0.3 % over (0.2327 s at rest of 0.2321 s); and the hogs took the CPUs of those other timing
    files for seconds (their own wall-clock bounds). On its own CPUs the load is exactly the hogs': one per CPU, so the
    calibration and the lane are slowed alike, and the rest of the machine keeps its CPUs. Yields the hog count: one
    per own CPU, or one per CPU of the machine where the affinity cannot be set (not Linux)."""
    try:
        allowed = sorted(os.sched_getaffinity(0))
        os.sched_setaffinity(0, set(allowed[-n:]))
    except (AttributeError, OSError):
        yield os.cpu_count() or 2
        return
    try:
        yield min(n, len(allowed))
    finally:
        os.sched_setaffinity(0, set(allowed))


def test_a_real_lane_on_a_loaded_machine_passes_and_the_same_slow_lane_at_rest_fails(tmp_path):
    with _own_cpus(2) as hog_count:
        _real_lane(tmp_path, hog_count)


def _real_lane(tmp_path, hog_count: int):
    cache = tmp_path / "cal.json"
    procs = 2
    work = lb._CAL_CODE   # the "lane": the same kind of CPU work as the calibration, two processes
    rest_cal = min(lb.calibrate(procs) for _ in range(3))
    lb.slowdown(rest_cal, "k", cache)
    budget = rest_cal * 1.5
    # a slow lane (eight times the work): fails. 19 Nov (the release gate failed twice on a busy machine): the at-rest record
    # is the fastest of three calibrations taken while the machine may still be busy, so it can read up to MAX_SLOWDOWN
    # (4x) too slow and the budget up to 1.5 x 4 = 6x the true at-rest time; three times the work then passed. More
    # than 6x the work fails whatever the load of the three calibrations was (the cap), and at rest as well.
    factor, _ = lb.slowdown(lb.calibrate(procs), "k", cache)
    assert not lb.judge("lane", lb.calibrate(procs, work * 8), budget, factor)[0]
    # the same lane while every CPU is busy: slower by the wall clock, judged at rest it passes
    hogs = _hogs(hog_count)   # every CPU the lane may use is busy: about 2x slower, inside the 4x cap
    try:
        time.sleep(0.5)
        before = lb.calibrate(procs)
        wall = lb.calibrate(procs, work)
        after = lb.calibrate(procs)
    finally:
        for h in hogs:
            h.kill()
        for h in hogs:
            h.wait()
    # Nightly 19 Nov (55d3fc4c, failed twice): the first at-rest record (three calibrations in the first second) was itself taken while
    # other lanes of the nightly loaded the same CPUs (0.428 s where the hogs' own 2x on a quiet machine is 0.43 s), so the hogs'
    # load read as none. The record is the fastest of ALL calibrations, the ones taken after the hogs are gone included, the
    # same rule the real cache applies over many runs.
    rest_cal = min([rest_cal] + [lb.calibrate(procs) for _ in range(5)])
    cache = tmp_path / "cal-after.json"
    lb.slowdown(rest_cal, "k", cache)
    budget = rest_cal * 1.5
    factor, _ = lb.slowdown((before + after) / 2, "k", cache)
    assert factor > 1.2, (factor, before, after, rest_cal)   # the load is seen
    ok, line = lb.judge("lane", wall, budget, factor)
    assert ok, (line, wall, budget, factor)


def test_the_dev_gate_judges_its_lane_with_the_one_rule():
    dev = (ROOT / "scripts" / "dev-gate.sh").read_text(encoding="utf-8")
    assert 'lane_budget.py" judge --name "architecture lane"' in dev and 'cal_before="$(lane_cal)"' in dev
    assert dev.index('cal_before="$(lane_cal)"') < dev.index('arch_started="$(date +%s)"')
    assert 'failed+=("architecture lane budget")' in dev


# ---------------------------------------------------------------- 1. the precheck is the gate's own runner
STUB_GATE = """#!/usr/bin/env bash
echo "Change-impact gate for ${1:0:8} against abcdef12 (what runs live): 1 changed file(s), 2 processes"
echo "repo=$IMPACT_GIT_REPO base=${3:-none}"
if [ "$STUB_RESULT" = pass ]; then echo "[PASS] pytest core (part 1/1, 1 files)"; echo "RELEASE GATE PASSED for ${1:0:8} (x)"; exit 0; fi
echo "[FAIL] pytest . (part 1/1, 1 files) (exit 1)"
echo "RELEASE GATE FAILED for ${1:0:8}: pytest . (part 1/1, 1 files);  — do not deploy."
exit 1
"""


@pytest.mark.usefixtures("git_sandbox")
@pytest.mark.parametrize("result", ["pass", "fail"])
def test_the_precheck_prints_the_gates_lines_and_its_own_verdict(tmp_path, result):
    tool = tmp_path / "tool"
    (tool / "scripts").mkdir(parents=True)
    for name in ("impact-precheck.sh", "heavy-run.sh"):
        (tool / "scripts" / name).write_bytes((ROOT / "scripts" / name).read_bytes())
    (tool / "scripts" / "impact-gate.sh").write_text(STUB_GATE.replace("\\u2014", "—"), encoding="utf-8")
    repo = tmp_path / "repo"
    repo.mkdir()
    for args in (["init", "-q"], ["commit", "-q", "--allow-empty", "-m", "x"]):
        subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True)
    sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo, check=True, capture_output=True, text=True).stdout.strip()
    env = dict(os.environ, STUB_RESULT=result, MM_DEV_MEMORY_GUARD="0")
    run = subprocess.run(["bash", str(tool / "scripts" / "impact-precheck.sh"), sha, "--repo", str(repo), "--base", "b0"],
                         env=env, capture_output=True, text=True, timeout=60)
    out = run.stdout
    assert f"repo={repo} base=b0" in out and "Not run here" in out, out + run.stderr
    log = repo / "local-data" / "precheck-logs" / sha[:8] / f"precheck-{sha[:8]}.log"
    assert log.is_file()
    if result == "pass":
        assert run.returncode == 0 and f"PRECHECK PASSED {sha[:8]} (the change-impact selection since abcdef12" in out, out
    else:
        assert run.returncode == 1, out + run.stderr
        assert "[FAIL] pytest . (part 1/1, 1 files)" in out
        assert f"PRECHECK FAILED {sha[:8]}: pytest . (part 1/1, 1 files);" in out, out


def test_mm_impact_runs_the_gates_runner_on_the_commit_and_says_passed_or_failed():
    mm = (ROOT / "scripts" / "mm.ps1").read_text(encoding="utf-8-sig")
    verb = mm[mm.index("    'impact' {"):]
    verb = verb[:verb.index("\n    }\n")]
    assert "InWsl 'scripts/impact-precheck.sh'" in verb and "'--repo'" in verb and "--git-common-dir" in verb
    pre = (ROOT / "scripts" / "impact-precheck.sh").read_text(encoding="utf-8")
    assert 'bash "$HERE/scripts/impact-gate.sh" "$SHA"' in pre                # the gate's runner, never a copy
    assert "hotfix_plan" not in pre.replace("hotfix_plan.py impact with", "")  # no selection of its own
    assert 'heavy_run_acquire 1' in pre
    assert "PRECHECK PASSED $sha8" in pre and "PRECHECK FAILED $sha8" in pre
    assert "local-data/precheck-logs" in pre and "gate-logs" not in pre       # never deploy evidence
    assert "Not run here" in pre and "PLAYWRIGHT_OFF_UNTIL" in pre

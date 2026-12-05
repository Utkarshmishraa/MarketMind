"""T-2310 (T-2308 review: one gate shard at 115-151 s beside a ~40 s median; the weights knew 71 orchestrator files only):
the change-impact gate records per-file and per-test seconds of every suite it runs, plans shards on them, splits a heavy
file by test and starts the heaviest jobs first. Speed never comes from a dropped test: a split runs every collected
test exactly once, and a failed collection keeps the file whole."""
from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import xml.etree.ElementTree as ET


from gate_harness import BASH, LINUX, ROOT

_spec = importlib.util.spec_from_file_location("gate_shards", ROOT / "scripts/gate_shards.py")
gs = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gs)

IMPACT = (ROOT / "scripts" / "impact-gate.sh").read_text(encoding="utf-8")


def flat(shards):
    return [x for s in shards for x in s]


def test_a_heavy_file_is_split_by_test_and_every_test_lands_once_in_order():
    files = ["t/test_heavy.py", "t/test_a.py", "t/test_b.py"]
    ids = [f"t/test_heavy.py::test_{i}" for i in range(6)]
    weights = {"t/test_heavy.py": 90.0, "t/test_a.py": 10.0, "t/test_b.py": 10.0}
    tests = {ids[0]: 40.0}                       # one known slow test, the rest share the file's remaining estimate
    items = gs.split_items(files, 3, weights, tests, 30.0, lambda f: ids if f == "t/test_heavy.py" else [])
    pieces = [i for i in items if i.startswith("t/test_heavy.py::")]
    assert len(pieces) == 3                      # 90 s over a 36.7 s share: three pieces, one per shard
    assert " ".join(pieces).split() == ids       # contiguous, in collection order, each id once
    shards = gs.plan(items, 3, weights)
    assert sorted(flat(shards)) == sorted(items)
    loads = sorted(sum(weights[x] for x in s) for s in shards)
    assert loads[-1] < 90.0                      # the heaviest shard is no longer the whole heavy file


def test_no_split_without_a_collection_below_the_threshold_or_on_one_shard():
    files = ["t/test_heavy.py", "t/test_a.py"]
    weights = {"t/test_heavy.py": 90.0, "t/test_a.py": 1.0}
    ids = ["t/test_heavy.py::test_1", "t/test_heavy.py::test_2"]
    assert gs.split_items(files, 3, dict(weights), {}, 30.0, lambda f: []) == files            # collection failed
    assert gs.split_items(files, 3, dict(weights), {}, 30.0, lambda f: ids[:1]) == files       # one test: whole
    assert gs.split_items(files, 1, dict(weights), {}, 30.0, lambda f: ids) == files           # one shard
    assert gs.split_items(files, 3, dict(weights), {}, 0.0, lambda f: ids) == files            # switched off
    assert gs.split_items(files, 3, {"t/test_heavy.py": 20.0}, {}, 30.0, lambda f: ids) == files   # under 30 s


def test_shard_count_grows_with_the_estimate_up_to_the_cap():
    files = [f"t/test_{i}.py" for i in range(4)]
    w = {f: 40.0 for f in files}
    assert gs.shard_count(files, 1, w) == 1                                  # no cap given: as asked
    assert gs.shard_count(files, 1, w, max_shards=8, target_seconds=30) == 6   # 160 s / 30 s
    assert gs.shard_count(files, 1, w, max_shards=3, target_seconds=30) == 3
    assert gs.shard_count(files, 2, {}, max_shards=8, target_seconds=30) == 2  # unknown files: 0.3 s each


def _junit(path, cases):
    suite = ET.Element("testsuite")
    for classname, name, secs in cases:
        ET.SubElement(suite, "testcase", classname=classname, name=name, time=str(secs))
    ET.ElementTree(ET.Element("testsuites")).getroot().append(suite)
    ET.ElementTree(suite).write(path)


def test_durations_records_files_and_tests_and_a_split_file_sums_its_pieces(tmp_path):
    prefix = tmp_path / "p.part"
    (tmp_path / "p.part.1").write_text("t/test_heavy.py::test_0\nt/test_a.py\n", encoding="utf-8")
    (tmp_path / "p.part.2").write_text("t/test_heavy.py::Test::test_1[x]\n", encoding="utf-8")
    _junit(tmp_path / "1.xml", [("t.test_heavy", "test_0", 30.0), ("t.test_a", "test_a", 2.0)])
    _junit(tmp_path / "2.xml", [("t.test_heavy.Test", "test_1[x]", 20.0)])
    cache = tmp_path / "cache.json"
    cache.write_text(json.dumps({"files": {"t/test_old.py": 5.0}, "tests": {"t/test_heavy.py::gone": 9.0}}))
    assert gs.main(["durations", "--cache", str(cache), "--files-prefix", str(prefix), "--shards", "2",
                    str(tmp_path / "1.xml"), str(tmp_path / "2.xml")]) == 0
    data = json.loads(cache.read_text())
    assert data["files"] == {"t/test_a.py": 2.0, "t/test_heavy.py": 50.0, "t/test_old.py": 5.0}
    assert data["tests"]["t/test_heavy.py::test_0"] == 30.0
    assert data["tests"]["t/test_heavy.py::Test::test_1[x]"] == 20.0
    assert "t/test_heavy.py::gone" not in data["tests"]          # a file that ran replaces its old test list
    assert gs.load_weights([str(cache)], "tests")["t/test_a.py::test_a"] == 2.0


def test_the_impact_gate_plans_every_suite_on_its_own_recorded_seconds():
    assert '--weights "$durf"' in IMPACT and '--split-over' in IMPACT and '--junitxml' in IMPACT
    assert 'gate_shards.py" durations --cache "$durf"' in IMPACT      # every Python suite, not only the orchestrator
    hot = (ROOT / "scripts" / "hotfix-check.sh").read_text(encoding="utf-8")
    assert "durations-impact-${RUN_DIR//\\//_}.json" in hot and "--split-over 30" in hot


def _queue_code() -> str:
    """The impact gate's job queue and planner (from the queue to the end of the planner's functions), as it runs."""
    queue = IMPACT[IMPACT.index("# ---- the job queue"):IMPACT.index("# ---- end of the job queue")]
    end = IMPACT.index("# ---- end of the planner")
    return queue + IMPACT[IMPACT.index("pycmd() {"):end]


def _run(tmp_path, snippet: str, jobs: int = 1) -> subprocess.CompletedProcess:
    script = tmp_path / "run.sh"
    script.write_text(
        "set -uo pipefail\n"
        f"W={tmp_path}/w; WT=$W/tmp; S={tmp_path}/s; mkdir -p $W/res $WT $S\n"   # owner 11 Nov 2026: tests' temp is $WT
        f"CORE_PY={sys.executable}; AI_PY={sys.executable}; LOW=(); JOBS={jobs}; GATE_CACHE={tmp_path}/cache\n"
        "declare -A LABEL=(); n_jobs=0\n" + _queue_code() + "\n" + snippet, encoding="utf-8")
    return subprocess.run([BASH, str(script)], capture_output=True, text=True, timeout=300)


def test_jobs_start_heaviest_first(tmp_path):
    r = _run(tmp_path, 'for e in 5 120 0 40; do spec "$e" "j$e" "job $e" "$W" sh -c "echo j$e >>$W/order"; done\n'
                       'queue_heaviest_first; wait; cat $W/order\n')
    assert r.stdout.split() == ["j120", "j40", "j5", "j0"], r.stdout + r.stderr


def test_a_heavy_file_runs_split_over_shards_and_every_test_runs_exactly_once(tmp_path):
    proj = tmp_path / "s" / "proj"
    (proj / "t").mkdir(parents=True)
    (proj / "t" / "test_heavy.py").write_text(
        "import pytest\n@pytest.mark.parametrize('v', range(6))\ndef test_v(v):\n"
        "    open('" + str(tmp_path) + "/ran', 'a').write(f'heavy{v}\\n')\n", encoding="utf-8")
    for n in ("a", "b"):
        (proj / "t" / f"test_{n}.py").write_text(
            f"def test_{n}():\n    open('{tmp_path}/ran', 'a').write('{n}\\n')\n", encoding="utf-8")
    (tmp_path / "cache").mkdir()
    (tmp_path / "cache" / "durations-impact-proj.json").write_text(
        json.dumps({"files": {"t/test_heavy.py": 120.0, "t/test_a.py": 5.0, "t/test_b.py": 5.0}}))
    (proj / "conftest.py").write_text("", encoding="utf-8")   # as core/conftest.py: node ids relative to the run dir
    (tmp_path / "s" / "scripts").mkdir()
    (tmp_path / "s" / "scripts" / "gate_shards.py").write_bytes((ROOT / "scripts" / "gate_shards.py").read_bytes())
    r = _run(tmp_path, 'printf "t/test_heavy.py\\nt/test_a.py\\nt/test_b.py\\n" >$W/py1.txt\n'
                       'plan_suite 1 proj $W/py1.txt py 1\n'
                       'for i in "${!SPEC_ID[@]}"; do echo "SPEC ${SPEC_EST[$i]} ${SPEC_LABEL[$i]}"; done\n'
                       'queue_heaviest_first; wait\n'
                       'for r in "${REC[@]}"; do IFS="|" read -r prefix n durf xmls <<<"$r"; '
                       '"$CORE_PY" "$S/scripts/gate_shards.py" durations --cache "$durf" --files-prefix "$prefix" '
                       '--shards "$n" "${xmls}"*.xml; done\n'
                       'cat $W/res/*.rc\n', jobs=3)
    specs = [line for line in r.stdout.splitlines() if line.startswith("SPEC ")]
    assert len(specs) == 3, r.stdout + r.stderr                  # 130 s over a 30 s target, capped at 3 processes
    assert any("items" in s for s in specs)                      # a shard runs single tests of the heavy file
    ran = sorted((tmp_path / "ran").read_text().split())
    assert ran == sorted(["a", "b"] + [f"heavy{v}" for v in range(6)])   # every test exactly once
    assert set(r.stdout.split()[-3:]) == {"0"}
    cache = json.loads((tmp_path / "cache" / "durations-impact-proj.json").read_text())
    assert set(cache["files"]) == {"t/test_heavy.py", "t/test_a.py", "t/test_b.py"}
    assert cache["files"]["t/test_heavy.py"] < 120.0             # this run's measured seconds replace the old ones
    assert len([k for k in cache["tests"] if k.startswith("t/test_heavy.py::test_v[")]) == 6


# --- T-2579: a failed job keeps its reason in the gate log -----------------------------------------------------------
GUARD_LOG = ("\n".join(["....................."] * 3) + "\n"
             + "_____ test_git_writers_leave_an_inherited_git_dir_untouched _____\n"
             + "E       AssertionError: inner run failed\n"
             + "E         FAILED tests/ops/test_t2387_nightly_window.py::test_stopping - ValueError: invalid literal\n"
             + "E       assert 1 == 0\n"
             + "\n".join(f"traceback line {i}" for i in range(40)) + "\n"
             + "FAILED tests/ops/test_t1628_git_env_isolation.py::test_git_writers_leave_an_inherited_git_dir_untouched\n"
             + "[FAIL] guards — 1 failed, 300 passed (3 shards, one pytest process per group of files)\n"
             + "GUARDS FAILED abcd1234 (60 s)\n")


def test_failure_detail_keeps_the_assertion_text_before_the_tail():
    detail = gs.failure_detail(GUARD_LOG)
    assert "E         FAILED tests/ops/test_t2387_nightly_window.py::test_stopping - ValueError" in detail
    assert detail.index("E       AssertionError: inner run failed") < detail.index("--- end of the log:")
    assert "FAILED tests/ops/test_t1628_git_env_isolation.py::" in detail and "GUARDS FAILED abcd1234" in detail
    assert "traceback line 3\n" not in detail                       # noise between them stays out
    many = "\n".join(f"E   line {i}" for i in range(200))
    assert "... 120 more failure lines" in gs.failure_detail(many)


def test_failure_detail_names_a_failed_windows_script_test_and_why():
    """Old behaviour (gate 384818ec, 14 Nov): the Windows script tests' verdict showed only the last 15 lines of the
    runner's log, another test's passing output; the failed test's name and its FAIL: line were cut."""
    log = ("  Test-NightlyCompact.ps1 failed\n"
           "FAIL: dry run lacks '--network none': {\"ok\": true, \"action\": \"skip\"}\n"
           + "".join(f"ok   case {i}\n" for i in range(40))
           + "[FAIL] Windows script tests — 1 of 14 scripts failed: Test-NightlyCompact.ps1\n"
           + "".join(f"ok   tail {i}\n" for i in range(20)))
    detail = gs.failure_detail(log)
    assert "  Test-NightlyCompact.ps1 failed" in detail
    assert "FAIL: dry run lacks '--network none'" in detail
    assert detail.index("FAIL: dry run lacks") < detail.index("--- end of the log:")
    assert "ok   case 3\n" not in detail


def test_failure_detail_names_a_failed_vitest_test_and_its_error():
    """Old behaviour (gate a584a9fd, 14 Nov): a Vitest job's verdict showed only its last 15 lines (one code frame and
    the counts); the FAIL line naming each failed test and its AssertionError were cut."""
    log = (" FAIL  tests/t552-dashboard-one-screen.test.jsx > T-552 visuals > breadth is the KPI only\n"
           "AssertionError: expected { id: 'stocks' } to match object { change: 'of 49' }\n"
           + "".join(f"     {i}|   code frame line\n" for i in range(40))
           + " FAIL  tests/t3268-short-screen-text.test.jsx > T-3268 short on-screen text > Options\n"
           "Error: ENOENT: no such file or directory\n"
           + "".join(f" ok tests/ok{i}.test.js (3 tests)\n" for i in range(20))
           + " Test Files  2 failed | 158 passed (160)\n")
    detail = gs.failure_detail(log)
    assert " FAIL  tests/t552-dashboard-one-screen.test.jsx > T-552 visuals > breadth is the KPI only" in detail
    assert "AssertionError: expected { id: 'stocks' }" in detail and "Error: ENOENT" in detail
    assert " FAIL  tests/t3268-short-screen-text.test.jsx > T-3268 short on-screen text > Options" in detail
    assert detail.index("AssertionError") < detail.index("--- end of the log:")
    assert "code frame line" not in detail


def test_the_impact_gate_verdict_prints_why_a_guard_shard_failed(tmp_path):
    """Old behaviour (31 Oct, dff9958e): the verdict printed the FAILED lines and the last 15 log lines, sorted with
    the other verdicts, so the guard's assertion text was lost."""
    verdict = IMPACT[IMPACT.index("# ---- verdict: fail closed"):IMPACT.index("secs=$(( $(date +%s) - T0 ))")]
    w = tmp_path / "w"
    (w / "res").mkdir(parents=True)
    (w / "res" / "guards.log").write_text(GUARD_LOG, encoding="utf-8")
    (w / "res" / "guards.rc").write_text("1\n", encoding="utf-8")
    (w / "res" / "ok.log").write_text("3 passed in 1.0s\n", encoding="utf-8")
    (w / "res" / "ok.rc").write_text("0\n", encoding="utf-8")
    script = tmp_path / "verdict.sh"
    script.write_text("set -uo pipefail\n"
                      f"W={w}; S={ROOT}; CORE_PY={sys.executable}; failed=()\n"
                      "declare -A LABEL=([guards]='guards — tests/guards.txt' [ok]='a suite')\n"
                      + verdict + '\necho "FAILED_LIST=${failed[*]}"\n', encoding="utf-8")
    out = subprocess.run([BASH, str(script)], capture_output=True, text=True, timeout=120).stdout
    assert "[FAIL] guards — tests/guards.txt (exit 1)" in out and "[PASS] a suite — 3 passed in 1.0s" in out
    why = out[out.index("---- why guards — tests/guards.txt failed:"):]
    assert "E         FAILED tests/ops/test_t2387_nightly_window.py::test_stopping - ValueError" in why
    assert "FAILED_LIST=guards — tests/guards.txt" in out

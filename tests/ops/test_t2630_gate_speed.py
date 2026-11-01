"""T-2630 / T-2631 / T-2635 (1 Nov 2026, measured gate logs): the change-impact gate's floor and its learning.

* T-2630: gate 2e40b442 took 50 s because the guards always had half the processes while every other job took 1-3 s.
  The guards now take all the processes when the selection's estimated seconds fit in one shard, the split otherwise.
* T-2631: the core and core/broker suites' per-file seconds were never recorded (the root pytest.ini made the repository
  root pytest's rootdir, so junit named 'core.ideas.tests...' and nothing matched 'ideas/tests/...').
* T-2635: every verdict line carries its job's wall seconds; a nightly full-suite log no longer rotates a release's gate
  evidence out of local-data/gate-logs (and five releases no nightly log).
Real gate code on fixed inputs; no elapsed-time assertion (T-1709)."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys

import pytest

from gate_harness import BASH, LINUX, ROOT

linux = pytest.mark.skipif(not LINUX, reason="needs bash on Linux (the gate runs in WSL)")
IMPACT = (ROOT / "scripts" / "impact-gate.sh").read_text(encoding="utf-8")
RUN_GATE = (ROOT / "scripts" / "run-gate.sh").read_text(encoding="utf-8")


def _planner_code() -> str:
    """The impact gate's job queue and planner (queue, pycmd .. the end of the planner's functions), as it runs."""
    queue = IMPACT[IMPACT.index("# ---- the job queue"):IMPACT.index("# ---- end of the job queue")]
    end = IMPACT.index("# ---- end of the planner")
    return queue + IMPACT[IMPACT.index("pycmd() {"):end]


def _run(tmp_path, snippet: str, jobs: int = 6) -> subprocess.CompletedProcess:
    s = tmp_path / "s"
    (s / "scripts").mkdir(parents=True, exist_ok=True)
    shutil.copy(ROOT / "scripts" / "gate_shards.py", s / "scripts" / "gate_shards.py")
    script = tmp_path / "run.sh"
    script.write_text(
        "set -uo pipefail\n"
        f"W={tmp_path}/w; S={s}; mkdir -p $W/res $W/tmp\n"
        f"MIA_PY={sys.executable}; AIAD_PY={sys.executable}; LOW=(); JOBS={jobs}; GATE_CACHE={tmp_path}/cache\n"
        "GUARDS_SPLIT=$(( JOBS / 2 > 2 ? JOBS / 2 : 2 ))\n"
        "get() { awk -F'\\t' -v k=\"$1\" '$1 == k {print $2}' \"$W/plan.txt\"; }\n"
        "declare -A LABEL=(); n_jobs=0\n" + _planner_code() + "\n" + snippet, encoding="utf-8")
    return subprocess.run([BASH, str(script)], capture_output=True, text=True, timeout=300)


def _cache(tmp_path, name: str, files: dict) -> None:
    (tmp_path / "cache").mkdir(exist_ok=True)
    (tmp_path / "cache" / name).write_text(json.dumps({"files": files}), encoding="utf-8")


# --- T-2630 ------------------------------------------------------------------------------------------------------------
def test_the_guards_split_is_decided_after_the_plan_and_read_by_the_guards():
    """Old behaviour: GUARDS_JOBS was fixed at JOBS/2 when the guards were queued, before anything was known."""
    assert 'GUARDS_JOBS="$GUARDS_SPLIT"' in IMPACT and 'GUARDS_JOBS_FILE="$W/guards-jobs"' in IMPACT
    assert 'GUARDS_JOBS="$(( JOBS / 2' not in IMPACT
    write = IMPACT.index('mv "$W/guards-jobs.tmp" "$W/guards-jobs"')
    assert IMPACT.index('hotfix_plan.py" impact') < write < IMPACT.index("queue_heaviest_first\nwait")


@linux
@pytest.mark.parametrize("est, want", [("0", "6"), ("29.5", "6"), ("30", "6"), ("30.1", "3"), ("600", "3"),
                                       ("unknown", "3"), ("", "3")])
def test_the_guards_get_every_process_only_when_the_rest_fits_in_one_shard(tmp_path, est, want):
    r = _run(tmp_path, f'guards_jobs_for "{est}"\n')
    assert r.stdout.split() == [want], r.stdout + r.stderr


@linux
def test_the_selection_estimate_adds_the_planners_own_seconds(tmp_path):
    _cache(tmp_path, "durations-impact-core.json", {"ideas/tests/test_a.py": 10.0, "ideas/tests/test_b.py": 5.5})
    _cache(tmp_path, "durations-impact-jobs.json", {"vitest": 3.0, "node": 1.0})
    (tmp_path / "w").mkdir()
    (tmp_path / "w" / "plan.txt").write_text(
        "AREAS\tweb\nPYTEST\tcore\tideas/tests/test_a.py ideas/tests/test_b.py\nTIMING\tcore\tideas/tests/test_a.py\n"
        "VITEST\tcore/web/a.test.jsx\nNODE\tcore/x.test.js\n", encoding="utf-8")
    r = _run(tmp_path, "selection_estimate\n")
    assert float(r.stdout.split()[-1]) == pytest.approx(10.0 + 5.5 + 10.0 + 3.0 + 1.0), r.stdout + r.stderr
    (tmp_path / "w" / "plan.txt").write_text("PYTEST\tcore\tideas/tests/test_new.py\n", encoding="utf-8")
    r = _run(tmp_path, "selection_estimate\n")             # a file without a record counts the planner's default
    assert float(r.stdout.split()[-1]) == pytest.approx(0.3), r.stdout + r.stderr


def _guard_tree(tmp_path):
    t = tmp_path / "tree"
    for rel in ("scripts/guards.sh", "scripts/heavy-run.sh", "scripts/gate_shards.py", "tests/ops/architecture/source_scan.py"):
        (t / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / rel, t / rel)
    (t / "tests" / "guards.txt").write_text("tests/test_g1.py\ntests/test_g2.py\ntests/test_g3.py\n", encoding="utf-8")
    for n in (1, 2, 3):
        (t / "tests" / f"test_g{n}.py").write_text("def test_g():\n    assert True\n", encoding="utf-8")
    return t


@linux
@pytest.mark.parametrize("content, shards", [("3\n", 3), ("garbage\n", 1), ("0\n", 1), (None, 1)])
def test_guards_take_the_process_count_the_gate_wrote_after_its_collection(tmp_path, content, shards):
    tree = _guard_tree(tmp_path)
    jobs_file = tmp_path / "guards-jobs"
    if content is not None:
        jobs_file.write_text(content, encoding="utf-8")
    env = {**os.environ, "MIA_PY": sys.executable, "GATE_CACHE": str(tmp_path / "cache"), "GUARDS_JOBS": "1",
           "GUARDS_JOBS_FILE": str(jobs_file), "GUARDS_JOBS_WAIT": "0", "TMPDIR": str(tmp_path)}
    r = subprocess.run([BASH, str(tree / "scripts" / "guards.sh"), str(tree), "lbl"], capture_output=True, text=True,
                       env=env, timeout=300)
    assert r.returncode == 0 and "GUARDS PASSED lbl" in r.stdout, r.stdout + r.stderr
    assert "3 passed" in r.stdout and f"({shards} shards," in r.stdout, r.stdout


# --- T-2631 ------------------------------------------------------------------------------------------------------------
@linux
def test_the_core_suites_seconds_are_recorded_under_a_root_pytest_ini(tmp_path):
    """Old behaviour: the root pytest.ini named the junit cases 'core.ideas.tests.test_a' and the durations file of the
    core suite was never written."""
    s = tmp_path / "s"
    (s / "core" / "ideas" / "tests").mkdir(parents=True)
    (s / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")           # as the repository root
    (s / "core" / "conftest.py").write_text("", encoding="utf-8")
    for n in ("a", "b"):
        (s / "core" / "ideas" / "tests" / f"test_{n}.py").write_text(
            f"class TestK:\n    def test_{n}1(self):\n        pass\n\ndef test_{n}2():\n    pass\n", encoding="utf-8")
    r = _run(tmp_path, 'printf "ideas/tests/test_a.py\\nideas/tests/test_b.py\\n" >$W/py1.txt\n'
                       'plan_suite 1 core $W/py1.txt py 1\nqueue_heaviest_first; wait\n'
                       'for r in "${REC[@]}"; do IFS="|" read -r prefix n durf xmls <<<"$r"; '
                       '"$MIA_PY" "$S/scripts/gate_shards.py" durations --cache "$durf" --files-prefix "$prefix" '
                       '--shards "$n" "${xmls}"*.xml; done\ncat $W/res/*.rc\n')
    assert set(r.stdout.split()) == {"0"}, r.stdout + r.stderr
    durf = tmp_path / "cache" / "durations-impact-core.json"
    assert durf.exists(), r.stdout + r.stderr
    data = json.loads(durf.read_text(encoding="utf-8"))
    assert set(data["files"]) == {"ideas/tests/test_a.py", "ideas/tests/test_b.py"}
    assert set(data["tests"]) == {"ideas/tests/test_a.py::TestK::test_a1", "ideas/tests/test_a.py::test_a2",
                                  "ideas/tests/test_b.py::TestK::test_b1", "ideas/tests/test_b.py::test_b2"}


def test_every_impact_suite_runs_with_its_own_folder_as_rootdir():
    pycmd = IMPACT[IMPACT.index("pycmd() {"):IMPACT.index("GATE_CACHE=")]
    assert 'CMD+=(--rootdir "$S/$1")' in pycmd


# --- T-2637 ------------------------------------------------------------------------------------------------------------
HOTFIX = (ROOT / "scripts" / "hotfix-check.sh").read_text(encoding="utf-8")


@linux
def test_the_hotfix_lanes_test_names_match_the_recorded_seconds_under_a_root_pytest_ini(tmp_path):
    """Old behaviour (the hotfix lane's `"$MIA_PY" -m pytest` without --rootdir): the root pytest.ini named the cases
    'core.ideas.tests.test_a', so neither the per-file nor the per-test seconds keyed 'ideas/tests/...' matched."""
    s = tmp_path / "s"
    (s / "core" / "ideas" / "tests").mkdir(parents=True)
    (s / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")           # as the repository root
    (s / "core" / "conftest.py").write_text("", encoding="utf-8")
    for n in ("a", "b"):
        (s / "core" / "ideas" / "tests" / f"test_{n}.py").write_text(
            f"class TestK:\n    def test_{n}1(self):\n        pass\n\ndef test_{n}2():\n    pass\n", encoding="utf-8")
    line = next(ln for ln in HOTFIX.splitlines() if ln.startswith("PYCMD=("))   # the lane's one pytest command
    (tmp_path / "list.1").write_text("ideas/tests/test_a.py\nideas/tests/test_b.py\n", encoding="utf-8")
    script = tmp_path / "run.sh"
    script.write_text(
        f"set -u\nS={s}; RUN_DIR=core; MIA_PY={sys.executable}\n{line}\n"
        'cd "$S/$RUN_DIR" && "${PYCMD[@]}" ideas/tests/test_a.py ideas/tests/test_b.py -q -p no:cacheprovider '
        f'--junitxml={tmp_path}/r.xml || exit 1\n'
        f'"$MIA_PY" {ROOT}/scripts/gate_shards.py durations --cache {tmp_path}/d.json --files-prefix {tmp_path}/list '
        f'--shards 1 {tmp_path}/r.xml\n', encoding="utf-8")
    r = subprocess.run([BASH, str(script)], capture_output=True, text=True, timeout=120)
    assert r.returncode == 0 and "4 passed" in r.stdout, r.stdout + r.stderr
    data = json.loads((tmp_path / "d.json").read_text(encoding="utf-8"))
    assert set(data["files"]) == {"ideas/tests/test_a.py", "ideas/tests/test_b.py"}
    assert "ideas/tests/test_a.py::TestK::test_a1" in data["tests"] and len(data["tests"]) == 4


def test_every_hotfix_suite_run_uses_that_command():
    """The parts, the timing files and the planner's collection all run "${PYCMD[@]}" (one command, one rootdir); the
    only other pytest is the ops guards', which runs at the archive root (its rootdir is right already)."""
    assert 'PYCMD=("$MIA_PY" -m pytest --rootdir "$S/$RUN_DIR")' in HOTFIX
    runs = [ln for ln in HOTFIX.splitlines() if "-m pytest" in ln and not ln.lstrip().startswith("#")]
    assert len(runs) == 2 and 'check "ops guards' in runs[1] and '"$S" "$MIA_PY" -m pytest "${OPS[@]}"' in runs[1], runs
    assert HOTFIX.count('"${PYCMD[@]}"') == 3


# --- T-2635 ------------------------------------------------------------------------------------------------------------
@linux
def test_every_verdict_line_carries_its_jobs_wall_seconds(tmp_path):
    """Old behaviour: res/<id>.secs was written and never printed."""
    verdict = IMPACT[IMPACT.index("# ---- verdict: fail closed"):IMPACT.index("secs=$(( $(date +%s) - T0 ))")]
    res = tmp_path / "w" / "res"
    res.mkdir(parents=True)
    for jid, rc, secs, log in (("ok", 0, 12, "3 passed in 1.0s\n"), ("bad", 1, 47, "FAILED t.py::x\n"),
                               ("none", 5, 2, "no tests ran\n"), ("lost", None, None, "")):
        (res / f"{jid}.log").write_text(log, encoding="utf-8")
        if rc is not None:
            (res / f"{jid}.rc").write_text(f"{rc}\n", encoding="utf-8")
            (res / f"{jid}.secs").write_text(f"{secs}\n", encoding="utf-8")
    script = tmp_path / "verdict.sh"
    script.write_text("set -uo pipefail\n"
                      f"W={tmp_path}/w; S={ROOT}; MIA_PY={sys.executable}; failed=()\n"
                      "declare -A LABEL=([ok]='suite ok' [bad]='suite bad' [none]='suite none' [lost]='suite lost')\n"
                      + verdict, encoding="utf-8")
    out = subprocess.run([BASH, str(script)], capture_output=True, text=True, timeout=120).stdout
    assert "[PASS] suite ok — 3 passed in 1.0s [12 s]" in out, out
    assert "[FAIL] suite bad (exit 1) [47 s]" in out and "[SKIP] suite none — no tests collected [2 s]" in out
    assert "[FAIL] suite lost (exit missing) [? s]" in out


@linux
def test_nightly_logs_are_kept_apart_from_the_release_gate_logs(tmp_path):
    """Old behaviour: one `ls -dt | tail -n +6` rotation: three nightly runs pushed release evidence out."""
    fn = RUN_GATE[RUN_GATE.index("keep_gate_logs() {"):RUN_GATE.index('if [ "${1:-}" = "--cleanup" ]')]
    logs = tmp_path / "gate-logs"
    names = []
    for i in range(12):   # oldest first: impact, full alternating with more impact runs
        full = i % 3 == 0
        d = logs / f"r{i:02d}"
        d.mkdir(parents=True)
        mode = "full suite (scripts/release-gate.sh)" if full else "change-impact gate (scripts/impact-gate.sh)"
        (d / f"gate-r{i:02d}.log").write_text(f"memory limit: none\nmode: {mode}\nEXIT=0\n", encoding="utf-8")
        os.utime(d, (1_000_000 + i * 10, 1_000_000 + i * 10))
        names.append((f"r{i:02d}", full))
    script = tmp_path / "keep.sh"
    script.write_text("set -u\n" + fn + f'\nkeep_gate_logs "{logs}"\n', encoding="utf-8")
    r = subprocess.run([BASH, str(script)], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    kept = sorted(p.name for p in logs.iterdir())
    full_runs = [n for n, f in names if f]
    impact_runs = [n for n, f in names if not f]
    assert kept == sorted(full_runs[-3:] + impact_runs[-5:])
    assert "keep_gate_logs \"$REPO/local-data/gate-logs\"" in RUN_GATE and "tail -n +6" not in RUN_GATE

"""T-1531: `scripts/precheck.sh <area>` runs exactly the release gate's suites of that area, and every test file in the
repository is run by a gate suite.

Before, precheck.sh copied the gate's web block and hand-listed eight Python test folders; it had drifted (no aiad, no
test_restart_midday.py, no ADR-8 job, no TIMING handling), and 35 replay_lab test files and the ten Windows deploy
script tests ran in no gate at all. Now precheck is `release-gate.sh --area <area> HEAD`, every gate job has an area
(area_of), a subset run can never print the release verdict, and this file fails when a test file appears that no gate
suite runs."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from gate_harness import BASH, GATE_PATH, LINUX, ROOT, fake_repo, gate_text, job_table, recording_bin

GATE = gate_text()
linux = pytest.mark.skipif(not LINUX, reason="needs bash on Linux (the gate runs in WSL)")
START = "# ---------------------------------------------------------------- scheduler\n"


def _git_files() -> list[str]:
    out = subprocess.run(["git", "-c", "safe.directory=*", "-C", str(ROOT), "ls-files", "-co", "--exclude-standard"],
                         capture_output=True, text=True)
    if out.returncode != 0:   # an export without .git (the gate's own copy): walk the tree instead
        skip = {".git", "node_modules", ".next", ".venv", "local-data", "__pycache__"}
        return sorted(str(p.relative_to(ROOT)).replace("\\", "/") for p in ROOT.rglob("*")
                      if p.is_file() and not skip.intersection(p.relative_to(ROOT).parts))
    return [f for f in out.stdout.splitlines() if (ROOT / f).is_file()]


# ---- precheck is a thin caller of the gate ------------------------------------------------------------------------
PRECHECK_STUBS = {   # the real precheck.sh in a fake repo: every script it calls only records how it was called
    "scripts/release-gate.sh": 'echo "gate $*" >>"$LOG"; exit "${GATE_RC:-0}"\n',
    "scripts/heavy-run.sh": 'heavy_run_acquire() { echo "acquire $1 $2" >>"$LOG"; }\n',
    "scripts/cleanup-check.sh": 'echo "cleanup" >>"$LOG"\n',
    "scripts/market_hours_guard.py": "",
}
SUITE_TOOLS = ("pytest", "vitest", "npx", "playwright", "node", "next")


def _precheck(tmp_path: Path, area: str, gate_rc: int = 0):
    repo = fake_repo(tmp_path, real=("scripts/precheck.sh",), stubs=PRECHECK_STUBS)
    log = tmp_path / "calls.log"
    tools = recording_bin(tmp_path, (*SUITE_TOOLS, "python3", "git"), log)
    env = {**os.environ, "PATH": f"{tools}:{os.environ['PATH']}", "LOG": str(log), "GATE_RC": str(gate_rc)}
    out = subprocess.run([BASH, str(repo / "scripts" / "precheck.sh"), area], capture_output=True, text=True,
                         timeout=60, env=env)
    for line in out.stdout.splitlines():   # precheck keeps its logs in /tmp/precheck-logs.*: this run's go
        if line.startswith("precheck logs: /tmp/precheck-logs."):
            shutil.rmtree(line.split(": ", 1)[1], ignore_errors=True)
    calls = log.read_text(encoding="utf-8").splitlines() if log.exists() else []
    return out, calls, repo


@linux
@pytest.mark.parametrize("area, slots", [("python", 1), ("ops", 1), ("client", 1), ("all", 2)])
def test_precheck_runs_the_gate_area_and_no_suite_of_its_own(tmp_path, area, slots):
    out, calls, repo = _precheck(tmp_path, area)
    assert out.returncode == 0 and f"PRECHECK PASSED ({area})" in out.stdout, out.stdout + out.stderr
    assert [c for c in calls if c.startswith("gate ")] == [f"gate --area {area} HEAD"]   # the gate's own area run
    # T-1665: one heavy-run slot, two for `all` (the full gate)
    assert [c for c in calls if c.startswith("acquire ")] == [f"acquire {slots} precheck {area}"]
    assert ("cleanup" in calls) == (area in ("ops", "all"))
    guard = [c for c in calls if c.startswith("python3 ")]
    assert guard == ([f"python3 {repo}/scripts/market_hours_guard.py precheck {area}"] if area in ("client", "all")
                     else [])
    own = [c for c in calls if c.split()[0] in SUITE_TOOLS]
    assert own == [], f"precheck runs suites of its own (they belong in the gate's job table): {own}"


@linux
def test_precheck_fails_with_the_gate_and_refuses_an_unknown_area(tmp_path):
    out, calls, _ = _precheck(tmp_path / "red", "python", gate_rc=1)
    assert out.returncode == 1 and "PRECHECK FAILED (python)" in out.stdout and "PASSED" not in out.stdout
    out, calls, _ = _precheck(tmp_path / "bad", "web")
    assert out.returncode == 2 and "usage: precheck.sh client|python|ops|all" in out.stderr and calls == []


def _registered_ids(tmp_path: Path) -> list[str]:
    """Every job id the gate's job table registers, its orchestrator suite split into 8 shards (as on a big VM)."""
    return sorted(job_table(tmp_path, shards=8).jobs)


@linux
def test_every_gate_job_has_exactly_one_area_and_every_area_has_suites(tmp_path):
    # the job table itself stops (exit 2, job_table fails) when a job has no area; here: the split is the promised one
    fn = re.search(r"^area_of\(\) \{\n.*?^\}\n", GATE, re.S | re.M)
    assert fn, "release-gate.sh lost area_of"
    ids = _registered_ids(tmp_path)
    assert {"orch", "orch-plan", "orch-s1", "orch-s8", "server", "aiad", "restart", "replay", "ops", "vitest",
            "cliente2e", "dockerctx", "winps", "e2enode", "nodetest"} <= set(ids), ids
    script = fn.group(0) + 'for id in "$@"; do echo "$id $(area_of "$id")"; done\n'
    out = subprocess.run([BASH, "-c", script, "x", *ids], capture_output=True, text=True, timeout=30)
    areas = dict(line.split() for line in out.stdout.splitlines())
    assert [i for i, a in areas.items() if a not in ("client", "python", "ops")] == [], areas
    assert {a for a in areas.values()} == {"client", "python", "ops"}
    # the area split the precheck modes promise (scripts/precheck.sh header)
    assert areas["vitest"] == areas["cliente2e"] == areas["e2enode"] == areas["nodetest"] == "client"
    assert areas["orch"] == areas["orch-s1"] == areas["aiad"] == areas["replay"] == areas["restart"] == "python"
    assert areas["ops"] == areas["dockerctx"] == areas["winps"] == "ops"


@linux
def test_an_area_run_registers_only_that_areas_jobs(tmp_path):
    every = job_table(tmp_path / "all").jobs
    script = re.search(r"^area_of\(\) \{\n.*?^\}\n", GATE, re.S | re.M).group(0)
    out = subprocess.run([BASH, "-c", script + 'for id in "$@"; do echo "$id $(area_of "$id")"; done\n', "x", *every],
                         capture_output=True, text=True, timeout=30)
    area_of = dict(line.split() for line in out.stdout.splitlines())
    for area in ("client", "python", "ops"):
        assert sorted(job_table(tmp_path / area, area=area).jobs) == sorted(i for i in every if area_of[i] == area)


@linux
def test_an_unknown_area_or_a_job_without_area_stops_the_gate():
    bad = subprocess.run([BASH, str(GATE_PATH), "--area", "web", "HEAD"], capture_output=True, text=True, timeout=30)
    assert bad.returncode == 2 and "--area must be client, python, ops or all" in bad.stdout
    fn = re.search(r"^area_of\(\) \{\n.*?^\}\n", GATE, re.S | re.M).group(0)
    on = re.search(r"^area_on\(\) \{.*?^\}\n", GATE, re.S | re.M).group(0)
    out = subprocess.run([BASH, "-c", f"GATE_AREA=all\n{fn}{on}area_on brandnewjob; echo REGISTERED"],
                         capture_output=True, text=True, timeout=30)
    assert out.returncode == 2 and "REGISTERED" not in out.stdout and "has no area" in out.stdout


def _tail(tmp_path: Path, area: str, jobs: list[tuple[str, str]]):
    lines = ["set -uo pipefail", f"GATE_AREA={area}",
             "GATE_JOBS=4 GATE_MARKET_HOURS=0 GATE_ORCH_SHARDS=1 sha=fake0000 _jobsecs=",
             f'ROOT="{tmp_path}/root"; RES="$ROOT/res"; TMPS="$ROOT/tmp"; mkdir -p "$RES" "$TMPS"',
             'fail() { echo "$1" >>"$FAILED_FILE"; }',
             "declare -A JW=() JD=() JC=() JL=() JS=() JT0=() JT1=() PIDJ=() JNICE=() JE=() SPLIT=() SPLITCMD=() SHARDED=()",
             "ORDER=(); FAIL_ORDER=(); T_START=$(date +%s)"]
    for jid, cmd in jobs:
        lines += [f"ORDER+=({jid}); JW[{jid}]=1; JD[{jid}]=''; JS[{jid}]=pending; JL[{jid}]={jid}",
                  f"JC[{jid}]='" + cmd.replace("'", "'\\''") + "'"]
    out = subprocess.run([BASH, "-c", "\n".join(lines) + "\n" + GATE[GATE.index(START):]], capture_output=True,
                         text=True, timeout=60)
    return out.returncode, out.stdout + out.stderr


@linux
def test_a_subset_run_never_prints_the_release_verdict_and_stays_fail_closed(tmp_path):
    rc, out = _tail(tmp_path / "a", "python", [("a", 'echo "[PASS] a — 3 passed"')])
    assert rc == 0 and "GATE AREA python PASSED for fake0000" in out and "RELEASE GATE" not in out, out
    rc, out = _tail(tmp_path / "b", "python", [("a", 'echo "[PASS] a — 3 passed"'), ("b", 'echo "[FAIL] b"')])
    assert rc == 1 and "GATE AREA python FAILED for fake0000: b-fail-line" in out and "PASSED for" not in out, out
    rc, out = _tail(tmp_path / "c", "ops", [("a", 'echo "[PASS] a — 1 passed"'), ("b", 'echo "[PASS] b"; rm -rf "$RES"')])
    assert rc == 1 and "b-no-result" in out, out


@linux
def test_a_run_with_no_suite_fails(tmp_path):
    for area in ("all", "client"):
        rc, out = _tail(tmp_path / area, area, [])
        assert rc == 1 and "no-suites" in out and "PASSED" not in out, out


@linux
def test_the_full_gate_has_no_area_from_the_environment():
    # the pre-push hook runs `release-gate.sh <sha>`: only the command line selects a subset, so a stray variable in
    # the environment can never turn the release gate into a subset run (the gate's own argument handling, run)
    top = GATE[:GATE.index('COMMIT="${1:-HEAD}"')] + 'echo "AREA=$GATE_AREA REST=$*"\n'

    def area(*args):
        env = {**os.environ, "GATE_AREA": "python"}
        out = subprocess.run([BASH, "-c", top, "release-gate.sh", *args], capture_output=True, text=True, timeout=30,
                             env=env)
        return out.stdout.strip()
    assert area("abc1234") == "AREA=all REST=abc1234"
    assert area() == "AREA=all REST="
    assert area("--area", "ops", "abc1234") == "AREA=ops REST=abc1234"
    assert area("--area", "all") == "AREA=all REST="


# ---- every test file is run by a gate suite -----------------------------------------------------------------------
# Not tests, despite the name: modules of the product (the TEST/REPLAY mode switch and AIAD's test-mode gate) and the
# runner `mm test-js` uses for mia/tests/*.js (the gate's nodetest job runs those files itself).
NOT_TESTS = {"mia/orchestrator/test_mode.py", "aiad/src/aiad/api/test_gate.py", "scripts/test-js.sh"}
# docs/ holds audit and review records (one-off scripts kept as evidence; their checks are suite tests now:
# insight_data/tests/test_t372_definitions.py, trade_tracker/tests/test_t405_carried_legs.py). Nothing collects docs/.
RECORDS = ("docs/",)


def _pytest_roots(tmp_path: Path) -> list[str]:
    """dir/target of every pytest suite the gate's job table registers, repo-relative."""
    return [f"{d.removeprefix('$WORK').strip('/')}/{target}".strip("/")
            for _, d, target in job_table(tmp_path).pysuites]


@linux
def test_every_python_test_file_is_under_a_gate_pytest_suite(tmp_path):
    roots = _pytest_roots(tmp_path)
    assert "mia/replay_lab/tests" in roots and "mia/orchestrator/tests" in roots and "tests/ops" in roots, roots
    tests = [f for f in _git_files() if re.search(r"(^|/)(test_[^/]*|[^/]*_test)\.py$", f)]
    outside = [f for f in tests if f not in NOT_TESTS and not f.startswith(RECORDS)
               and not any(f == r or f.startswith(r + "/") for r in roots)]
    assert outside == [], f"test files no gate suite runs (add them to a suite in release-gate.sh or delete them): {outside}"


def test_every_shell_and_powershell_test_is_run_by_the_gate():
    # the gate's shell-test loop went with its last script (the WSL-era installer test, 24 Oct): a new
    # scripts/test-*.sh would run in no gate job
    shell = [f for f in _git_files() if re.fullmatch(r"scripts/test-[^/]+\.sh", f) and f not in NOT_TESTS]
    assert shell == [], f"shell tests no gate job runs: {shell}"
    ps = [f for f in _git_files() if re.search(r"(^|/)Test-[^/]+\.ps1$", f)]
    assert ps and all(f.startswith("deploy/docker/tests/") for f in ps), ps
    # T-2123: the one runner (scripts/win-script-tests.sh) runs every one of the commit's scripts when none is named,
    # and the full gate names none
    runner = (ROOT / "scripts" / "win-script-tests.sh").read_text(encoding="utf-8")
    assert 'for f in "$TREE"/deploy/docker/tests/Test-*.ps1; do' in runner
    assert 'bash "$WORK/scripts/win-script-tests.sh" "$WORK" "$LOGS/windows-script-tests.log" ||' in GATE


@linux
def test_every_node_test_file_is_run_by_the_gate(tmp_path):
    files = _git_files()
    ops = "\n".join((ROOT / f).read_text(encoding="utf-8", errors="replace") for f in files
                    if f.startswith("tests/ops/") and f.endswith(".py"))
    # tests/e2e/*.test.cjs: the gate's "e2e node tests" job; other *.test.cjs outside mia/web (Vitest owns
    # mia/web/tests): each is run by a tests/ops file with node --test
    e2e = job_table(tmp_path).jobs["e2enode"].command
    want = sorted(f"$WORK/{f}" for f in files if re.fullmatch(r"tests/e2e/[^/]+\.test\.cjs", f))
    assert e2e[e2e.index("--test") - 1] == "node" and sorted(e2e[e2e.index("--test") + 1:]) == want, e2e
    for f in [f for f in files if f.endswith(".test.cjs") and not f.startswith(("mia/web/", "tests/e2e/"))]:
        assert f'"node", "--test", "{f}"' in ops, f"{f}: no gate suite runs it"
    assert [f for f in files if f.endswith(".test.cjs") and f.startswith("tests/e2e/") and f.count("/") != 2] == []
    # tests/e2e/*.cjs: every file is a helper some file requires or imports (T-1645: the old Desk's *-ui.cjs browser panels
    # and its browser smoke are deleted; none may come back unrun)
    assert not [f for f in files if re.fullmatch(r"tests/e2e/[^/]+-ui\.cjs", f)]
    every = "\n".join((ROOT / f).read_text(encoding="utf-8", errors="replace") for f in files
                      if f.endswith((".cjs", ".js", ".ts", ".sh")) and not f.startswith("tests/e2e/__"))
    for f in [f for f in files if re.fullmatch(r"tests/e2e/[^/]+\.cjs", f) and not f.endswith(".test.cjs")]:
        name = f.rsplit("/", 1)[1]
        assert re.search(rf"require\('\./{re.escape(name)}'\)|/tests/e2e/{re.escape(name)}'|tests/e2e/{re.escape(name)}\b"
                         rf"|\$HERE/{re.escape(name)}", every), f"{f}: neither a gate suite nor used by one"
    # mia/web: Vitest collects tests/**/*.test.*, Playwright tests/e2e (both gate jobs of the client area)
    web = [f for f in files if f.startswith("mia/web/") and re.search(r"\.(test|spec)\.(c?js|jsx|mjs|ts|tsx)$", f)]
    assert [f for f in web if not f.startswith("mia/web/tests/")] == []

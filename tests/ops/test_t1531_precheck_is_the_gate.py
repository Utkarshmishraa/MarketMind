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

ROOT = Path(__file__).resolve().parents[2]
GATE_PATH = ROOT / "scripts" / "release-gate.sh"
GATE = GATE_PATH.read_text(encoding="utf-8")
PRECHECK = (ROOT / "scripts" / "precheck.sh").read_text(encoding="utf-8")
BASH = shutil.which("bash")
linux = pytest.mark.skipif(BASH is None or os.name == "nt", reason="needs bash on Linux (the gate runs in WSL)")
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
def test_precheck_runs_the_gate_area_and_no_suite_of_its_own():
    assert 'release-gate.sh" --area "$WHAT" HEAD' in PRECHECK
    code = "\n".join(line.split("#", 1)[0] for line in PRECHECK.splitlines())   # commands only, not comments
    own = [w for w in ("pytest", "vitest", "next build", "client-e2e.sh", "node --test", "playwright") if w in code.lower()]
    assert own == [], f"precheck runs suites of its own (they belong in the gate's job table): {own}"
    assert re.search(r'case "\$WHAT" in client\|python\|ops\|all\)', PRECHECK)


def _registered_ids() -> list[str]:
    """Every job id the gate's job table can register, variables resolved the way the table resolves them."""
    table = GATE[GATE.index("# --- web clients"):GATE.index("# The order of the failed-suite list")]
    table = "\n".join("" if line.lstrip().startswith("#") else line for line in table.splitlines())
    loop_mia = re.search(r"for d in ([^;]+); do\n\s+i=\$\(\(i\+1\)\); \[ -d \"\$WORK/mia/\$d\" \] && pysuite \"mia\$i\"", table)
    loop_sh = re.search(r"for t in ([^;]+); do\n\s+\[ -f \"\$WORK/scripts/\$t\.sh\" \] && job \"\$t\"", table)
    assert loop_mia   # no shell-test loop since its last script (the WSL-era installer test) was deleted 24 Oct
    ids = []
    for m in re.finditer(r'(?:^|[;&|{]\s*|\s)(?:job|pysuite) "?([A-Za-z0-9_${}-]+)"?\s', table, re.M):
        raw = m.group(1)
        if raw == "mia$i":
            ids += [f"mia{k}" for k in range(1, len(loop_mia.group(1).split()) + 1)]
        elif raw == "$t":
            ids += loop_sh.group(1).split() if loop_sh else []
        elif raw == "ui-$n":
            ids += ["ui-desk-v2-a-ui", "ui-desk-reramp-ui"]
        elif "$" not in raw:
            ids.append(raw)
    ids += [f"orch-plan", "orch-s1", "orch-s8"]   # pysuite's own shard jobs of the sharded orchestrator suite
    return sorted(set(ids))


@linux
def test_every_gate_job_has_exactly_one_area_and_every_area_has_suites():
    fn = re.search(r"^area_of\(\) \{\n.*?^\}\n", GATE, re.S | re.M)
    assert fn, "release-gate.sh lost area_of"
    ids = _registered_ids()
    assert {"orch", "server", "aiad", "restart", "replay", "ops", "vitest", "cliente2e", "uiagg", "dockerctx",
            "winps"} <= set(ids), ids
    script = fn.group(0) + 'for id in "$@"; do echo "$id $(area_of "$id")"; done\n'
    out = subprocess.run([BASH, "-c", script, "x", *ids], capture_output=True, text=True, timeout=30)
    areas = dict(line.split() for line in out.stdout.splitlines())
    assert [i for i, a in areas.items() if a not in ("client", "python", "ops")] == [], areas
    assert {a for a in areas.values()} == {"client", "python", "ops"}
    # the area split the precheck modes promise (scripts/precheck.sh header)
    assert areas["vitest"] == areas["cliente2e"] == areas["uiagg"] == areas["ui-desk-v2-a-ui"] == areas["e2enode"] == "client"
    assert areas["orch"] == areas["orch-s1"] == areas["aiad"] == areas["replay"] == areas["restart"] == "python"
    assert areas["ops"] == areas["dockerctx"] == areas["winps"] == "ops"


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


def test_the_full_gate_has_no_area_from_the_environment():
    # the pre-push hook runs `release-gate.sh <sha>`: only the command line selects a subset, so a stray variable in
    # the environment can never turn the release gate into a subset run
    assert re.search(r"^GATE_AREA=all$", GATE, re.M)
    assert 'if [ "${1:-}" = --area ]; then GATE_AREA="${2:-}"' in GATE


# ---- every test file is run by a gate suite -----------------------------------------------------------------------
# Not tests, despite the name: modules of the product (the TEST/REPLAY mode switch and AIAD's test-mode gate) and the
# runner `mm test-js` uses for mia/tests/*.js (the gate's nodetest job runs those files itself).
NOT_TESTS = {"mia/orchestrator/test_mode.py", "aiad/src/aiad/api/test_gate.py", "scripts/test-js.sh"}
# docs/ holds audit and review records (one-off scripts kept as evidence; their checks are suite tests now:
# insight_data/tests/test_t372_definitions.py, trade_tracker/tests/test_t405_carried_legs.py). Nothing collects docs/.
RECORDS = ("docs/",)


def _pytest_roots() -> list[str]:
    roots = []
    for m in re.finditer(r'^\s*(?:\[[^\]]*\] && )?pysuite \S+ "[^"]*" "\$WORK(/[^"]*)?" (\S+)', GATE, re.M):
        base, target = (m.group(1) or "").strip("/"), m.group(2)
        if target == '"$d"':
            continue
        roots.append(f"{base}/{target}".strip("/"))
    loop = re.search(r'for d in ([^;]+); do\n\s+i=\$\(\(i\+1\)\); \[ -d "\$WORK/mia/\$d" \] && pysuite "mia\$i"', GATE)
    roots += [f"mia/{d}" for d in loop.group(1).split()]
    return roots


def test_every_python_test_file_is_under_a_gate_pytest_suite():
    roots = _pytest_roots()
    assert "mia/replay_lab/tests" in roots and "mia/orchestrator/tests" in roots and "tests/ops" in roots, roots
    tests = [f for f in _git_files() if re.search(r"(^|/)(test_[^/]*|[^/]*_test)\.py$", f)]
    outside = [f for f in tests if f not in NOT_TESTS and not f.startswith(RECORDS)
               and not any(f == r or f.startswith(r + "/") for r in roots)]
    assert outside == [], f"test files no gate suite runs (add them to a suite in release-gate.sh or delete them): {outside}"


def test_every_shell_and_powershell_test_is_run_by_the_gate():
    loop = re.search(r"for t in ([^;]+); do\n\s+\[ -f \"\$WORK/scripts/\$t\.sh\" \]", GATE)
    shell = [f for f in _git_files() if re.fullmatch(r"scripts/test-[^/]+\.sh", f) and f not in NOT_TESTS]
    assert sorted(shell) == sorted(f"scripts/{t}.sh" for t in (loop.group(1).split() if loop else [])), shell
    ps = [f for f in _git_files() if re.search(r"(^|/)Test-[^/]+\.ps1$", f)]
    assert ps and all(f.startswith("deploy/docker/tests/") for f in ps), ps
    assert 'for f in "$wdir"/deploy/docker/tests/Test-*.ps1; do' in GATE
    assert 'want=$(ls "$WORK"/deploy/docker/tests/Test-*.ps1' in GATE   # every one of the commit's scripts must run


def test_every_node_test_file_is_run_by_the_gate():
    files = _git_files()
    ops = "\n".join((ROOT / f).read_text(encoding="utf-8", errors="replace") for f in files
                    if f.startswith("tests/ops/") and f.endswith(".py"))
    # tests/e2e/*.test.cjs: the gate's "e2e node tests" job; other *.test.cjs outside mia/web (Vitest owns
    # mia/web/tests): each is run by a tests/ops file with node --test
    assert 'e2e_node=("$WORK"/tests/e2e/*.test.cjs)' in GATE and 'node --test "${e2e_node[@]}"' in GATE
    for f in [f for f in files if f.endswith(".test.cjs") and not f.startswith(("mia/web/", "tests/e2e/"))]:
        assert f'"node", "--test", "{f}"' in ops, f"{f}: no gate suite runs it"
    assert [f for f in files if f.endswith(".test.cjs") and f.startswith("tests/e2e/") and f.count("/") != 2] == []
    # tests/e2e/*.cjs: the *-ui.cjs scripts are the gate's browser panels (glob); every other file is a helper some
    # file requires or imports, or the browser smoke that run-smoke.sh starts
    assert 'for f in "$WORK"/tests/e2e/desk-v2-*-ui.cjs "$WORK"/tests/e2e/*-ui.cjs; do' in GATE
    every = "\n".join((ROOT / f).read_text(encoding="utf-8", errors="replace") for f in files
                      if f.endswith((".cjs", ".js", ".ts", ".sh")) and not f.startswith("tests/e2e/__"))
    for f in [f for f in files if re.fullmatch(r"tests/e2e/[^/]+\.cjs", f) and not f.endswith(("-ui.cjs", ".test.cjs"))]:
        name = f.rsplit("/", 1)[1]
        assert re.search(rf"require\('\./{re.escape(name)}'\)|/tests/e2e/{re.escape(name)}'|tests/e2e/{re.escape(name)}\b"
                         rf"|\$HERE/{re.escape(name)}", every), f"{f}: neither a gate suite nor used by one"
    # mia/web: Vitest collects tests/**/*.test.*, Playwright tests/e2e (both gate jobs of the client area)
    web = [f for f in files if f.startswith("mia/web/") and re.search(r"\.(test|spec)\.(c?js|jsx|mjs|ts|tsx)$", f)]
    assert [f for f in web if not f.startswith("mia/web/tests/")] == []

"""T-3643 (15 Nov 2026): gate PASSED 82cf46f3, then the deploy's web image build failed on a TypeScript error
('components/ai/ai-screens.ts:231 t.n is unknown') and rolled back. The only type check of the gate was the browser set's
next build, and that is off through deploy/ops.conf PLAYWRIGHT_OFF_UNTIL. Now every client change runs the type check of
next build on its own (plan line TYPECHECK, gate job 'tsc', scripts/web-typecheck.cjs), whatever the Playwright switch
says. Each test fails on the old code: the plan had no typecheck, the gate queued no type check while Playwright was off,
and nothing failed a commit with a type error before the deploy build."""
from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path, PurePosixPath

from gate_harness import BASH

ROOT = Path(__file__).resolve().parents[2]
GATE = (ROOT / "scripts" / "impact-gate.sh").read_text(encoding="utf-8").replace("\r\n", "\n")
CHECK = ROOT / "scripts" / "web-typecheck.cjs"

_spec = importlib.util.spec_from_file_location("hotfix_plan_t3643", ROOT / "scripts" / "hotfix_plan.py")
hp = importlib.util.module_from_spec(_spec)
sys.modules["hotfix_plan_t3643"] = hp
_spec.loader.exec_module(hp)

TREE = {
    "core/ideas/__init__.py": "", "core/ideas/core.py": "X = 1\n",
    "core/web/lib/format.ts": "export const f = 1;\n",
    "core/web/tests/format.test.ts": "import {f} from '../lib/format';\n",
    "tests/impact-always.txt": "",
}


def _plan(changed):
    def read(p):
        return TREE.get(p, "")

    def listdir(prefix, suffixes):
        return sorted(f for f in TREE if f.startswith(prefix) and PurePosixPath(f).suffix in suffixes)
    return hp.impact(changed, read, listdir, "", ())


def test_every_client_change_and_only_a_client_change_selects_the_type_check():
    for changed in (["core/web/lib/format.ts"], ["core/web/tests/format.test.ts"], ["core/config/ui/layout.json"],
                    ["core/web/package-lock.json"]):
        assert _plan(changed)["typecheck"] == "core/web/tsconfig.json", changed
    for changed in (["core/ideas/core.py"], ["docs/BOARD.md"], ["scripts/impact-gate.sh"]):
        assert _plan(changed)["typecheck"] == "", changed
    assert (ROOT / hp.WEB_TSCONFIG).is_file()
    assert "print(f\"TYPECHECK\\t{r['typecheck']}\")" in (ROOT / "scripts" / "hotfix_plan.py").read_text(encoding="utf-8")


def _typescript_install() -> Path:
    """The client's own node_modules as the gate gets it (nm_for of core/web's lock, scripts/nm-cache.sh)."""
    out = subprocess.run([BASH, "-c", f'. "{ROOT}/scripts/nm-cache.sh"; nm_for "{ROOT}/core/web" ""'],
                         capture_output=True, text=True, timeout=600, env={**os.environ, "PATH": f"/opt/node/bin:{os.environ['PATH']}"})
    nm = Path(out.stdout.strip().splitlines()[-1]) if out.stdout.strip() else None
    assert nm and (nm / "typescript" / "package.json").is_file(), f"no client node_modules from nm_for: {out.stdout}{out.stderr}"
    return nm


def _client(tmp_path: Path, files: dict[str, str]) -> Path:
    """A throw-away repository copy: the real check script and a small client with the real tsconfig's strictness."""
    s = tmp_path / "src"
    (s / "scripts").mkdir(parents=True)
    (s / "scripts" / "web-typecheck.cjs").write_text(CHECK.read_text(encoding="utf-8"), encoding="utf-8")
    web = s / "core" / "web"
    cfg = json.loads((ROOT / "core" / "web" / "tsconfig.json").read_text(encoding="utf-8"))
    cfg["include"] = ["**/*.ts", "**/*.tsx"]
    for rel, text in {"tsconfig.json": json.dumps(cfg), **files}.items():
        (web / rel).parent.mkdir(parents=True, exist_ok=True)
        (web / rel).write_text(text, encoding="utf-8")
    return s


def _gate_jobs(tmp_path: Path, s: Path, nm: Path) -> subprocess.CompletedProcess:
    """The gate's own code from the Playwright switch to the queue, on a plan selecting the browser set and the type
    check, on a day Playwright is off; ``spec`` runs the type check job's real command in its folder."""
    off = GATE[GATE.index("# owner, 11 Nov 2026 (deploy/ops.conf PLAYWRIGHT_OFF_UNTIL, one reader"):GATE.index("pycmd() {")]
    jobs = GATE[GATE.index('vit="$(get VITEST)"; node_t='):GATE.index("queue_heaviest_first\nwait")]
    w = tmp_path / "w"
    w.mkdir()
    (w / "plan.txt").write_text("AREAS\tweb\nVITEST\t\nNODE\t\nPS\t\nPLAYWRIGHT\tcore/web/playwright.config.ts\n"
                                "TYPECHECK\tcore/web/tsconfig.json\n", encoding="utf-8")
    (tmp_path / "ops.conf").write_text("PLAYWRIGHT_OFF_UNTIL=2027-01-05\n", encoding="utf-8")
    script = (f'W="{w}"; S="{ROOT}"; IN_SESSION=0; CLIENT_NM="{nm}"; export PATH="/opt/node/bin:$PATH"\n'
              "get() { awk -F'\\t' -v k=\"$1\" '$1 == k {print $2}' \"$W/plan.txt\"; }\n"
              "job_est() { echo \"$2\"; }\n"
              'spec() { local id="$2" dir="$4"; shift 4; echo "JOB $id"; [ "$id" = tsc ] && (cd "$dir" && "$@"); '
              'echo "RC $id $?"; }\n'
              + off + f'\nS="{s}"\n' + jobs)
    env = {**os.environ, "MM_TEST_CLOCK": "1", "MM_NOW": "2026-12-05T20:00:00+05:30",
           "MM_OPS_CONF": str(tmp_path / "ops.conf")}
    return subprocess.run([BASH, "-c", script], env=env, capture_output=True, text=True, timeout=300)


def test_a_commit_with_a_type_error_fails_the_gate_while_playwright_is_off(tmp_path):
    nm = _typescript_install()
    bad = _client(tmp_path / "bad", {
        "lib/screens.ts": "type Row = { m: number };\nexport const n = (t: Row): number => t.n;\n"})
    out = _gate_jobs(tmp_path / "bad", bad, nm)
    assert out.returncode == 0, out.stderr
    assert "[OFF] Playwright browser set: off until" in out.stdout
    assert "JOB browser" not in out.stdout            # the browser set and its next build stay off
    assert "JOB tsc" in out.stdout and "RC tsc 1" in out.stdout, out.stdout
    assert "lib/screens.ts" in out.stdout and "[FAIL] web type check" in out.stdout


def test_the_type_check_passes_clean_code_and_ignores_test_files_as_next_build_does(tmp_path):
    nm = _typescript_install()
    good = _client(tmp_path / "good", {
        "lib/screens.ts": "type Row = { m: number };\nexport const n = (t: Row): number => t.m;\n",
        # next build filters test and spec files (next/dist/lib/typescript/runTypeCheck.js): never a gate failure
        "tests/screens.test.ts": "export const x: number = 'not a number';\n",
        "tests/e2e/page.spec.ts": "export const y: string = 1;\n"})
    out = _gate_jobs(tmp_path / "good", good, nm)
    assert out.returncode == 0, out.stderr
    assert "RC tsc 0" in out.stdout and "[PASS] web type check: 3 files, 0 errors" in out.stdout, out.stdout
    # it only reads the client: no emit and no .tsbuildinfo beside the Vitest and guard jobs
    for d in (good / "core" / "web", good / "core" / "web" / "lib", good / "core" / "web" / "tests"):
        assert not [f for f in os.listdir(d) if f.endswith((".tsbuildinfo", ".js"))], d


def test_the_verdict_records_the_type_checks_seconds_and_the_estimate_counts_it():
    assert "for id in vitest node winps browser tsc; do" in GATE
    est = GATE[GATE.index("selection_estimate() {"):GATE.index("guards_jobs_for() {")]
    assert '[ -z "$(get TYPECHECK)" ] || total=' in est


# T-4123: the JSDoc check of the client's JavaScript (tsconfig.checkjs.json: checkJs on lib/ first) runs after the next
# build check, in the change-impact gate's job and in the full gate. Each test fails on the old code: the check read
# tsconfig.json alone (checkJs off), so a JSDoc type error in lib/*.js passed, and the full gate had no web type check.
def _js_client(tmp_path: Path, files: dict[str, str]) -> Path:
    checkjs = (ROOT / "core" / "web" / "tsconfig.checkjs.json").read_text(encoding="utf-8")
    s = _client(tmp_path, {"tsconfig.checkjs.json": checkjs, "lib/format.ts": "export const f = 1;\n", **files})
    (s / "core" / "web" / "node_modules").symlink_to(_typescript_install(), target_is_directory=True)
    return s


def _check(s: Path) -> subprocess.CompletedProcess:
    return subprocess.run(["node", str(s / "scripts" / "web-typecheck.cjs"), "."], cwd=s / "core" / "web",
                          capture_output=True, text=True, timeout=300,
                          env={**os.environ, "PATH": f"/opt/node/bin:{os.environ['PATH']}"})


BAD_JS = "/** @param {number} n */\nexport const twice = (n) => n * 2;\nexport const x = twice('one');\n"


def test_a_jsdoc_type_error_in_lib_javascript_fails_the_check(tmp_path):
    out = _check(_js_client(tmp_path, {"lib/twice.js": BAD_JS}))
    assert out.returncode == 1, out.stdout
    assert "[PASS] web type check" in out.stdout                       # next build's own check still passes
    assert "lib/twice.js" in out.stdout and "[FAIL] web JSDoc check: 1 error(s)" in out.stdout, out.stdout


def test_a_file_still_on_the_backlog_and_clean_javascript_pass(tmp_path):
    out = _check(_js_client(tmp_path, {"lib/twice.js": "// @ts-nocheck T-4123 backlog\n" + BAD_JS,
                                       "lib/plain.js": "/** @param {number} n */\nexport const half = (n) => n / 2;\n"}))
    assert out.returncode == 0, out.stdout
    assert "[PASS] web JSDoc check:" in out.stdout and "0 errors (tsconfig.checkjs.json, checkJs)" in out.stdout


def test_the_client_has_the_jsdoc_config_and_the_full_gate_runs_the_check_after_the_build(tmp_path):
    cfg = json.loads((ROOT / "core" / "web" / "tsconfig.checkjs.json").read_text(encoding="utf-8"))
    assert cfg["extends"] == "./tsconfig.json" and cfg["compilerOptions"]["checkJs"] is True
    assert "lib/**/*" in cfg["include"]
    main = json.loads((ROOT / "core" / "web" / "tsconfig.json").read_text(encoding="utf-8"))["compilerOptions"]
    assert main["strict"] is True and main["allowJs"] is True                # .ts / .tsx stay strict, as next build
    from gate_harness import job_table
    job = job_table(tmp_path).jobs["webtsc"]
    assert job.deps == ("clientbuild",), job
    assert job.command == ("run", "web type check", "$WEB/core/web", "timeout", "300", "node",
                           "$WEB/scripts/web-typecheck.cjs", "."), job.command

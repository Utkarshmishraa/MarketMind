"""T-3796 (17 Nov 2026 06:44): the release gate passed, then the deploy's web image build failed on
'Selector "[data-atm='true'] > td" is not pure' in components/market-insight/InsightScreen.module.css and rolled back.
The gate's only next build is the browser set's, off through deploy/ops.conf PLAYWRIGHT_OFF_UNTIL. Now every client
change (plan line TYPECHECK) also runs the CSS check (gate job 'css', scripts/web-csscheck.cjs): every stylesheet
through next build's own CSS pipeline, CSS modules in pure mode, ~1 s. The same in the hotfix lane. Each test fails on
the old code: the gate and the hotfix check queued no CSS check, and nothing failed the 17 Nov stylesheet before the
deploy build."""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

from gate_harness import BASH

ROOT = Path(__file__).resolve().parents[2]
GATE = (ROOT / "scripts" / "impact-gate.sh").read_text(encoding="utf-8").replace("\r\n", "\n")
HOTFIX = (ROOT / "scripts" / "hotfix-check.sh").read_text(encoding="utf-8").replace("\r\n", "\n")
CHECK = ROOT / "scripts" / "web-csscheck.cjs"

# the 17 Nov rule as it reached the deploy (fcd35c02a anchored it to the tables' own classes)
IMPURE = ".oiTable td { color: red; }\n\n[data-atm='true'] > td { background: var(--s3); }\n"
PURE = (".oiTable [data-atm='true'] > td, .bgrid [data-atm='true'] > td { background: red; }\n"
        ":global(.dark) .card { color: red; }\n:is(td, th).x { color: red; }\n"
        "@media (max-width: 600px) { .card td { padding: 0; } }\n@keyframes pulse { from { opacity: 0; } to { opacity: 1; } }\n")
GLOBAL = "td { color: red; }\n[data-x] > td { color: blue; }\n"   # a global stylesheet: no pure rule applies


def _next_install() -> Path:
    """The client's own node_modules as the gate gets it (nm_for of core/web's lock, scripts/nm-cache.sh)."""
    out = subprocess.run([BASH, "-c", f'. "{ROOT}/scripts/nm-cache.sh"; nm_for "{ROOT}/core/web" ""'],
                         capture_output=True, text=True, timeout=600,
                         env={**os.environ, "PATH": f"/opt/node/bin:{os.environ['PATH']}"})
    nm = Path(out.stdout.strip().splitlines()[-1]) if out.stdout.strip() else None
    assert nm and (nm / "next" / "package.json").is_file(), f"no client node_modules from nm_for: {out.stdout}{out.stderr}"
    return nm


def _client(tmp_path: Path, files: dict[str, str]) -> Path:
    s = tmp_path / "src"
    (s / "scripts").mkdir(parents=True)
    (s / "scripts" / "web-csscheck.cjs").write_text(CHECK.read_text(encoding="utf-8"), encoding="utf-8")
    web = s / "core" / "web"
    for rel, text in {"package.json": '{"name": "client", "private": true}\n', **files}.items():
        (web / rel).parent.mkdir(parents=True, exist_ok=True)
        (web / rel).write_text(text, encoding="utf-8")
    return s


def _gate_jobs(tmp_path: Path, s: Path, nm: Path) -> subprocess.CompletedProcess:
    """The gate's own code from the Playwright switch to the queue, on a plan selecting the browser set and the type
    check, on a day Playwright is off; ``spec`` runs only the CSS job's real command in its folder."""
    off = GATE[GATE.index("# owner, 11 Nov 2026 (deploy/ops.conf PLAYWRIGHT_OFF_UNTIL, one reader"):GATE.index("pycmd() {")]
    jobs = GATE[GATE.index('vit="$(get VITEST)"; node_t='):GATE.index("queue_heaviest_first\nwait")]
    w = tmp_path / "w"
    w.mkdir()
    (w / "plan.txt").write_text("AREAS\tweb\nVITEST\t\nNODE\t\nPS\t\nPLAYWRIGHT\tcore/web/playwright.config.ts\n"
                                "TYPECHECK\tcore/web/tsconfig.json\n", encoding="utf-8")
    (tmp_path / "ops.conf").write_text("PLAYWRIGHT_OFF_UNTIL=2026-12-02\n", encoding="utf-8")
    script = (f'W="{w}"; S="{ROOT}"; IN_SESSION=0; CLIENT_NM="{nm}"; export PATH="/opt/node/bin:$PATH"\n'
              "get() { awk -F'\\t' -v k=\"$1\" '$1 == k {print $2}' \"$W/plan.txt\"; }\n"
              "job_est() { echo \"$2\"; }\n"
              'spec() { local id="$2" dir="$4"; shift 4; echo "JOB $id"; [ "$id" = css ] && (cd "$dir" && "$@"); '
              'echo "RC $id $?"; }\n'
              + off + f'\nS="{s}"\n' + jobs)
    env = {**os.environ, "MM_TEST_CLOCK": "1", "MM_NOW": "2026-11-17T20:00:00+05:30",
           "MM_OPS_CONF": str(tmp_path / "ops.conf")}
    return subprocess.run([BASH, "-c", script], env=env, capture_output=True, text=True, timeout=300)


def test_the_17_nov_stylesheet_fails_the_gate_while_playwright_is_off(tmp_path):
    nm = _next_install()
    bad = _client(tmp_path / "bad", {"components/InsightScreen.module.css": IMPURE, "app/globals.css": GLOBAL})
    out = _gate_jobs(tmp_path / "bad", bad, nm)
    assert out.returncode == 0, out.stderr
    assert "[OFF] Playwright browser set: off until" in out.stdout
    assert "JOB browser" not in out.stdout            # the browser set and its next build stay off
    assert "JOB css" in out.stdout and "RC css 1" in out.stdout, out.stdout
    # next's own words, the line and the file, as the deploy's build printed them
    assert ("components/InsightScreen.module.css:3: Selector \"[data-atm='true'] > td\" is not pure" in out.stdout), out.stdout
    assert "[FAIL] web CSS check: 1 stylesheet(s) next build rejects" in out.stdout


def test_pure_modules_and_global_stylesheets_pass_and_nothing_is_written(tmp_path):
    nm = _next_install()
    good = _client(tmp_path / "good", {"components/InsightScreen.module.css": PURE, "app/globals.css": GLOBAL})
    web = good / "core" / "web"
    before = sorted(p.relative_to(web).as_posix() for p in web.rglob("*") if "node_modules" not in p.parts)
    out = _gate_jobs(tmp_path / "good", good, nm)
    assert out.returncode == 0, out.stderr
    assert "RC css 0" in out.stdout and "[PASS] web CSS check: 2 stylesheets (1 CSS modules, pure mode)" in out.stdout, out.stdout
    after = sorted(p.relative_to(web).as_posix() for p in web.rglob("*") if "node_modules" not in p.parts)
    assert after == before


def test_a_syntax_error_fails_and_a_missing_next_is_a_setup_failure(tmp_path):
    nm = _next_install()
    bad = _client(tmp_path / "syntax", {"components/Broken.module.css": ".a { color: red\n"})
    out = _gate_jobs(tmp_path / "syntax", bad, nm)
    assert "RC css 1" in out.stdout and "components/Broken.module.css:1: Unclosed block" in out.stdout, out.stdout
    bare = _client(tmp_path / "bare", {"a.module.css": ".a {}\n"})
    run = subprocess.run(["node", str(bare / "scripts" / "web-csscheck.cjs"), str(bare / "core" / "web")],
                         capture_output=True, text=True, timeout=120,
                         env={**os.environ, "PATH": f"/opt/node/bin:{os.environ['PATH']}"})
    assert run.returncode == 2 and "[FAIL] web CSS check: no next in" in run.stdout, run.stdout


def test_the_css_check_rides_the_type_checks_line_and_only_it():
    jobs = GATE[GATE.index('vit="$(get VITEST)"; node_t='):GATE.index("queue_heaviest_first\nwait")]
    css = [ln for ln in jobs.splitlines() if "web-csscheck.cjs" in ln]
    assert len(css) == 1 and css[0].startswith('[ -z "$tc" ] || spec ') and " css " in css[0], css
    assert "PLAYWRIGHT" not in css[0] and "timeout 120 node" in css[0]


# ---- the hotfix lane (scripts/hotfix-check.sh) runs the same CSS check on a web hotfix ----

def _hotfix_jobs(tmp_path: Path, s: Path, nm: Path, typecheck: str) -> subprocess.CompletedProcess:
    phase = HOTFIX[HOTFIX.index("link_modules() {"):HOTFIX.index("wait\nT_TIM=")]
    phase = "\n".join(ln for ln in phase.splitlines() if "web-typecheck.cjs" not in ln)   # the CSS job only
    w = tmp_path / "w"
    w.mkdir()
    (w / "plan.txt").write_text(f"VITEST\t\nTYPECHECK\t{typecheck}\n", encoding="utf-8")
    script = (f'S="{s}"; CLIENT_NM="{nm}"; export PATH="/opt/node/bin:$PATH"\n'
              f"get() {{ awk -F'\\t' -v k=\"$1\" '$1 == k {{print $2}}' \"{w}/plan.txt\"; }}\n"
              'check() { local name="$1" dir="$2"; shift 2; echo "JOB $name"; (cd "$dir" && "$@"); echo "RC $?"; }\n'
              'VIT=(); TC="$(get TYPECHECK)"\n' + phase + "\nwait\n")
    return subprocess.run([BASH, "-c", script], capture_output=True, text=True, timeout=300)


def test_a_web_hotfix_with_the_17_nov_stylesheet_fails_the_hotfix_check(tmp_path):
    nm = _next_install()
    bad = _client(tmp_path / "bad", {"components/InsightScreen.module.css": IMPURE})
    out = _hotfix_jobs(tmp_path / "bad", bad, nm, "core/web/tsconfig.json")
    assert out.returncode == 0, out.stderr
    assert "JOB web CSS check" in out.stdout and "RC 1" in out.stdout, out.stdout
    assert "is not pure" in out.stdout


def test_a_hotfix_without_a_client_change_runs_no_css_check(tmp_path):
    nm = _next_install()
    clean = _client(tmp_path / "none", {"components/InsightScreen.module.css": IMPURE})
    out = _hotfix_jobs(tmp_path / "none", clean, nm, "")
    assert out.returncode == 0, out.stderr
    assert "JOB" not in out.stdout, out.stdout

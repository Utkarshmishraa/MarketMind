"""Owner, 11 Nov 2026: "identify the areas which are slowing our development process and taking a lot of time. One such
candidate is Playwright tests. Identify all and switch them off for 3 weeks."

One dated switch, deploy/ops.conf PLAYWRIGHT_OFF_UNTIL (IST, inclusive), one reader (scripts/heavy-run.sh
heavy_playwright_off). Through that date no Playwright run starts: the change-impact gate's browser set and its next build
(one line says so), the full suite's client e2e (nightly, precheck client), the client e2e runner, the targeted runner and
the on-demand smoke. The day after, everything runs again with no code change; the specs stay. Each test fails on the old
behaviour (Playwright ran whatever the date)."""
from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

from gate_harness import BASH, job_table

ROOT = Path(__file__).resolve().parents[2]
HEAVY = ROOT / "scripts" / "heavy-run.sh"
CONF = (ROOT / "deploy" / "ops.conf").read_text(encoding="utf-8")


def _conf(key: str) -> str:
    m = re.search(rf'^{key}="?([^"\n]*)"?\s*$', CONF, re.M)
    return m.group(1) if m else ""


def _off(tmp_path: Path, now: str, conf_text: str | None = None) -> subprocess.CompletedProcess:
    env = {**os.environ, "MM_TEST_CLOCK": "1", "MM_NOW": now}
    if conf_text is not None:
        (tmp_path / "ops.conf").write_text(conf_text, encoding="utf-8")
        env["MM_OPS_CONF"] = str(tmp_path / "ops.conf")
    return subprocess.run([BASH, "-c", f'source "{HEAVY}"; heavy_playwright_off'], env=env, capture_output=True,
                          text=True, timeout=30)


def test_the_switch_is_the_owners_date_with_the_owners_words():
    # a new date is a new owner decision: this names the only allowed value
    assert _conf("PLAYWRIGHT_OFF_UNTIL") in ("", "2026-12-02")
    if _conf("PLAYWRIGHT_OFF_UNTIL"):
        assert "owner, 11 Nov 2026" in _conf("PLAYWRIGHT_OFF_WHY")


def test_off_through_the_date_inclusive_and_on_again_the_next_day_by_itself(tmp_path):
    conf = 'PLAYWRIGHT_OFF_UNTIL=2026-12-02\nPLAYWRIGHT_OFF_WHY="owner, 11 Nov 2026: off for 3 weeks"\n'
    first = _off(tmp_path, "2026-11-11T21:00:00+05:30", conf)
    assert first.returncode == 0
    assert first.stdout.count("\n") == 1, "one line"
    assert "off until 2026-12-02" in first.stdout and "owner" in first.stdout
    assert _off(tmp_path, "2026-12-02T23:59:00+05:30", conf).returncode == 0          # the last day (IST)
    assert _off(tmp_path, "2026-12-02T19:00:00+00:00", conf).returncode == 1          # 00:30 IST on 3 Dec
    back = _off(tmp_path, "2026-12-03T08:00:00+05:30", conf)
    assert back.returncode == 1 and back.stdout == ""


def test_an_empty_or_malformed_date_never_switches_playwright_off(tmp_path):
    for bad in ("", "2 Dec", "2026-12-2", "tomorrow"):
        assert _off(tmp_path, "2026-11-11T21:00:00+05:30", f"PLAYWRIGHT_OFF_UNTIL={bad}\n").returncode == 1, bad


def test_the_test_clock_counts_only_under_tests(tmp_path):
    conf = "PLAYWRIGHT_OFF_UNTIL=2000-01-01\n"
    env = {**os.environ, "MM_NOW": "1999-12-31T12:00:00+05:30", "MM_OPS_CONF": str(tmp_path / "ops.conf")}
    env.pop("MM_TEST_CLOCK", None)
    (tmp_path / "ops.conf").write_text(conf, encoding="utf-8")
    r = subprocess.run([BASH, "-c", f'source "{HEAVY}"; heavy_playwright_off'], env=env, capture_output=True,
                       text=True, timeout=30)
    assert r.returncode == 1, "MM_NOW outside MM_TEST_CLOCK=1 must not move the switch"


def test_the_full_suite_queues_no_client_e2e_while_off_and_queues_it_again_after(tmp_path):
    until = _conf("PLAYWRIGHT_OFF_UNTIL") or "2026-12-02"
    off = job_table(tmp_path / "off", env_extra={"MM_NOW": f"{until}T12:00:00+05:30"})
    assert "cliente2e" not in off.jobs
    assert "clientbuild" in off.jobs and "vitest" in off.jobs, "only Playwright is off, the build and Vitest stay"
    on = job_table(tmp_path / "on")   # the harness default: the day after the date
    assert "cliente2e" in on.jobs


def test_every_playwright_entry_point_asks_the_one_reader():
    for script in ("impact-gate.sh", "release-gate.sh", "client-e2e.sh", "collaboration-targeted-playwright.sh",
                   "post-deploy-smoke.sh"):
        text = (ROOT / "scripts" / script).read_text(encoding="utf-8")
        assert "heavy_playwright_off" in text, script
    for path in (ROOT / "scripts").iterdir():
        if path.is_file() and path.name != "heavy-run.sh":
            assert "PLAYWRIGHT_OFF_UNTIL=" not in path.read_text(encoding="utf-8", errors="replace"), \
                f"{path.name}: the date has one reader (heavy-run.sh)"


def test_the_change_impact_gate_drops_the_browser_set_and_its_build_and_says_so(tmp_path):
    gate = (ROOT / "scripts" / "impact-gate.sh").read_text(encoding="utf-8")
    start = gate.index("# owner, 11 Nov 2026 (deploy/ops.conf PLAYWRIGHT_OFF_UNTIL, one reader")
    block = gate[start:gate.index("pycmd() {")]
    # the plan's PLAYWRIGHT line is emptied before the browser job (and its next build) is specified
    assert gate.index("heavy_playwright_off") < gate.index('pw="$(get PLAYWRIGHT)"')
    assert 'echo "$PW_OFF"' in block and '$1 == "PLAYWRIGHT" { $2 = "" }' in block and "SKIPPED" in block
    # run the block on a fake plan: the browser set goes, the verdict's first SKIPPED line names the pause
    plan = tmp_path / "plan.txt"
    plan.write_text("AREAS\tweb\nSKIPPED\tsomething else\nVITEST\tALL\nPLAYWRIGHT\tcore/web/playwright.config.ts\n",
                    encoding="utf-8")
    script = (f'W="{tmp_path}"; S="{ROOT}"\n'
              "get() { awk -F'\\t' -v k=\"$1\" '$1 == k {print $2}' \"$W/plan.txt\"; }\n"
              + block + '\necho "PW=[$(get PLAYWRIGHT)]"; echo "FIRST=$(get SKIPPED | head -1)"; echo "VIT=$(get VITEST)"')
    env = {**os.environ, "MM_TEST_CLOCK": "1", "MM_NOW": f"{_conf('PLAYWRIGHT_OFF_UNTIL') or '2026-12-02'}T09:00:00+05:30"}
    if not _conf("PLAYWRIGHT_OFF_UNTIL"):
        (tmp_path / "ops.conf").write_text("PLAYWRIGHT_OFF_UNTIL=2026-12-02\n", encoding="utf-8")
        env["MM_OPS_CONF"] = str(tmp_path / "ops.conf")
    out = subprocess.run([BASH, "-c", script], env=env, capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    lines = out.stdout.splitlines()
    assert lines[0].startswith("[OFF] Playwright browser set: off until")
    assert "PW=[]" in lines and "VIT=ALL" in lines
    assert any(ln.startswith("FIRST=the Playwright browser set and its next build (off until") for ln in lines)


# The browser set kept by the 17 Nov 2026 duplicate cleanup (9 specs that a Vitest file or a page-wide sweep already
# covers were deleted). A spec leaves this list only with an owner-reviewed reason; the pause never removes one.
KEPT_SPECS = {
    "home-hydration.spec.ts", "live-23oct-clipped-text.spec.ts", "live-23oct-page-shift.spec.ts",
    "live-23oct-popovers.spec.ts", "t1105-chart-older-candles.spec.ts", "t1170-shell-fit.spec.ts",
    "t1171-phone-scroll.spec.ts", "t1309-sparse-pair-sync.spec.ts", "t1334-hard-to-exit-sound.spec.ts",
    "t1376-themed-scrollbars.spec.ts", "t1384-system-scroll.spec.ts", "t1394-charts.spec.ts",
    "t1394-feature-inventory.spec.ts", "t1394-shell.spec.ts", "t1481-phone-no-sideways.spec.ts",
    "t1484-keyboard-focus.spec.ts", "t1576-page-help-rail.spec.ts", "t1594-day-review.spec.ts",
    "t1666-one-drawer.spec.ts", "t1942-outside-close.spec.ts", "t2074-chart-phone-scroll.spec.ts",
    "t2086-page-scroll.spec.ts", "t2116-alerts-rail-strip.spec.ts", "t2118-chart-space-and-scroll.spec.ts",
    "t2555-loading-no-shift.spec.ts", "t2604-trades-phone-cls.spec.ts", "t2971-control-size.spec.ts",
    "t3133-page-crash.spec.ts", "t895-insight-redesign.spec.ts",
}


def test_the_specs_stay():
    specs = {p.name for p in (ROOT / "core" / "web" / "tests" / "e2e").glob("*.spec.ts")}
    assert sorted(KEPT_SPECS - specs) == [], "the switch pauses runs; it never deletes a spec"
    config = (ROOT / "core" / "web" / "playwright.config.ts").read_text(encoding="utf-8")
    block = config[config.index("export const BROWSER_SET"):config.index("};", config.index("export const BROWSER_SET"))]
    assert sorted(name for name in KEPT_SPECS if f"'{name}':" not in block) == [], "every kept spec stays in BROWSER_SET"

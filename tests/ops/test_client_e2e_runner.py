"""T-788: the client e2e server gets its machine role from a fixture, never from the host (/etc/marketmind/marketmind.conf)."""
import re
from pathlib import Path

RUNNER = Path(__file__).resolve().parents[2] / "scripts" / "client-e2e.sh"


def test_e2e_server_pins_the_machine_role_the_baselines_show():
    text = RUNNER.read_text(encoding="utf-8")
    start = text.index("node server.mjs -p \"$PORT\"")   # T-3512: the build is served by server.mjs (the owner stamp)
    assert "MARKETMIND_ROLE=live" in text[text.rindex("(cd \"$C\"", 0, start):start]


# Gate aaab946c: the wall-clock page budgets (T-1515 first content 1500 ms, T-1439 KPI strip 1.5 s) failed at 1509-1892 ms
# while they shared the CPUs with 8 Playwright workers and the gate's Python shards; alone they took 290-520 ms. A spec
# that asserts elapsed wall time carries @timing in its title, and the runner gives those specs one worker after the rest,
# inside the same "client e2e" verdict.

E2E = Path(__file__).resolve().parents[2] / "core" / "web" / "tests" / "e2e"
WALL_BUDGET = re.compile(r"Date\.now\(\)\s*-\s*t0[\s\S]{0,4000}?toBeLessThanOrEqual\(")


def test_wall_clock_budget_specs_are_tagged_timing():
    untagged = []
    for spec in sorted(E2E.glob("*.spec.ts")):
        text = spec.read_text(encoding="utf-8")
        if spec.name == "all-pages-verification.spec.ts" or not WALL_BUDGET.search(text):
            continue
        if "@timing" not in text:
            untagged.append(spec.name)
    assert untagged == [], f"wall-clock budget specs without @timing (they would run beside 8 workers): {untagged}"


def test_runner_runs_timing_specs_alone_inside_the_client_e2e_verdict():
    text = RUNNER.read_text(encoding="utf-8")
    assert 'step "client e2e" client-e2e --grep-invert @timing' in text
    timing = text[text.index("--grep @timing") - 200:text.index("--grep @timing")]
    assert "PW_WORKERS=1" in timing
    assert "[ \"$tcode\" = 0 ] || code=$tcode" in text, "a failed timing spec fails the client e2e verdict"


# Owner 24 Oct 2026: visual regression and screenshot evidence are retired (the owner checks the UI live in Chrome with the
# mm-live-check skill). Specs and the Desk browser scripts assert behaviour only; a baseline or a capture coming back
# would bring the slow, flaky pixel comparisons back into the gate.
REPO = Path(__file__).resolve().parents[2]
DESK_SCRIPTS = REPO / "tests" / "e2e"
CAPTURE = re.compile(r"toHaveScreenshot\(|\.screenshot\(")


def test_no_visual_baselines_or_screenshot_captures_in_the_gate_suites():
    assert not (E2E / "__screenshots__").exists(), "visual baselines are retired"
    found = [p.name for p in sorted(E2E.glob("*.spec.ts")) if p.name != "all-pages-verification.spec.ts"
             and CAPTURE.search(p.read_text(encoding="utf-8"))]
    found += [p.name for p in sorted(DESK_SCRIPTS.glob("*.cjs")) if CAPTURE.search(p.read_text(encoding="utf-8"))]
    assert found == [], f"screenshot capture in a gate suite (behaviour assertions only): {found}"
    config = (REPO / "core" / "web" / "playwright.config.ts").read_text(encoding="utf-8")
    assert "toHaveScreenshot" not in config and "snapshotPathTemplate" not in config


def test_the_runner_has_one_verdict_and_never_writes_baselines():
    text = RUNNER.read_text(encoding="utf-8")
    assert "visual regression" not in text and "UPDATE_SNAPSHOTS" not in text and "@visual" not in text

"""T-788: the client e2e server gets its machine role from a fixture, never from the host (/etc/mia/mia.conf)."""
import re
from pathlib import Path

RUNNER = Path(__file__).resolve().parents[2] / "scripts" / "client-e2e.sh"


def test_e2e_server_pins_the_machine_role_the_baselines_show():
    text = RUNNER.read_text(encoding="utf-8")
    start = text.index("./node_modules/.bin/next start -p \"$PORT\"")
    assert "MARKETMIND_ROLE=live" in text[text.rindex("(cd \"$C\"", 0, start):start]


# Gate aaab946c: the wall-clock page budgets (T-1515 first content 1500 ms, T-1439 KPI strip 1.5 s) failed at 1509-1892 ms
# while they shared the CPUs with 8 Playwright workers and the gate's Python shards; alone they took 290-520 ms. A spec
# that asserts elapsed wall time carries @timing in its title, and the runner gives those specs one worker after the rest,
# inside the same "client e2e" verdict.

E2E = Path(__file__).resolve().parents[2] / "mia" / "web" / "tests" / "e2e"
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
    assert "step \"client e2e\" client-e2e --grep-invert '@visual|@timing'" in text
    timing = text[text.index("--grep @timing") - 200:text.index("--grep @timing")]
    assert "PW_WORKERS=1" in timing
    assert "[ \"$tcode\" = 0 ] || code=$tcode" in text, "a failed timing spec fails the client e2e verdict"

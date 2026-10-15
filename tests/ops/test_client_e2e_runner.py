"""T-788: the client e2e server gets its machine role from a fixture, never from the host (/etc/mia/mia.conf)."""
from pathlib import Path

RUNNER = Path(__file__).resolve().parents[2] / "scripts" / "client-e2e.sh"


def test_e2e_server_pins_the_machine_role_the_baselines_show():
    text = RUNNER.read_text(encoding="utf-8")
    start = text.index("./node_modules/.bin/next start -p \"$PORT\"")
    assert "MARKETMIND_ROLE=live" in text[text.rindex("(cd \"$C\"", 0, start):start]


def test_e2e_builds_pin_the_version_shown_in_screenshots():
    # T-788: broker-risk-390 captured commit 14b02e7e in the header and failed on every later commit.
    root = RUNNER.parents[1]
    for script in ("scripts/precheck.sh", "scripts/release-gate-parallel.sh"):
        text = (root / script).read_text(encoding="utf-8")
        build = [line for line in text.splitlines() if "next build" in line and "NEXT_PUBLIC_AIAD_URL" in line]
        assert build and all("NEXT_PUBLIC_MARKETMIND_VERSION=e2e-fixture" in line for line in build), script

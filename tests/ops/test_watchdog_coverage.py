"""T-445 watchdog coverage (01 F18, F19, P2-7): mia-lan-gateway watched as an optional unit, an advisory when a listed
timer's last trigger is older than its period + 5 minutes, and status.json carries written_at.

Reads scripts/watchdog.sh and runs only its pure timer_overdue function in bash; touches no service."""
from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
WATCHDOG = (ROOT / "scripts" / "watchdog.sh").read_text(encoding="utf-8")


def _checks() -> dict[str, str]:
    block = re.search(r"^CHECKS=\((.*?)^\)", WATCHDOG, re.S | re.M).group(1)
    return {m.group(1): m.group(2) for m in re.finditer(r'^\s*"([\w-]+)\|([^|"]+)\|', block, re.M)}


def _timers() -> dict[str, int]:
    block = re.search(r"^TIMERS=\((.*?)^\)", WATCHDOG, re.S | re.M)
    assert block, "watchdog.sh has no TIMERS list"
    return {m.group(1): int(m.group(2)) for m in re.finditer(r'"([\w-]+)\|(\d+)"', block.group(1))}


def test_lan_gateway_is_watched_as_optional_unit():
    checks = _checks()
    assert "mia-lan-gateway" in checks
    assert checks["mia-lan-gateway"].startswith("http://127.0.0.1:3001/")
    # optional: the generic loop skips units that are not installed or not enabled, and it is not "required"
    assert 'systemctl cat "$unit.service" >/dev/null 2>&1 || continue' in WATCHDOG
    lib = (ROOT / "scripts" / "watchdog-lib.sh").read_text(encoding="utf-8")
    required = re.search(r"is_required\(\) \{ case \"\$1\" in ([^)]*)\)", lib).group(1)
    assert "mia-lan-gateway" not in required


def test_listed_timers_exist_as_units_with_sane_periods():
    timers = _timers()
    assert timers, "no timers listed"
    units = {p.name for d in ("deploy/systemd", "mia/deploy/systemd") for p in (ROOT / d).glob("*.timer")}
    for name, period in timers.items():
        assert f"{name}.timer" in units, name
        assert period >= 60
    assert "marketmind-watchdog" not in timers  # the watchdog cannot usefully judge its own timer


def test_timer_advisory_never_restarts():
    loop = WATCHDOG[WATCHDOG.index('for t in "${TIMERS[@]}"'):]
    loop = loop[: loop.index("\ndone") + 5]
    assert "advise " in loop and "LastTriggerUSec" in loop
    assert "restart" not in loop.replace("systemctl list-timers", "")
    assert "heal " not in loop


def test_status_json_has_written_at():
    printf = WATCHDOG[WATCHDOG.index("printf '{\"checked_at\""):]
    printf = printf[: printf.index("status.json")]
    assert '"written_at":"%s"' in printf
    # one argument per %s
    fmt = printf.split("'")[1]
    args = printf.split("'", 2)[2]
    assert fmt.count("%s") == len(re.findall(r'"\$\(|"\$\{(?!#)', args)), (fmt, args)


def _bash() -> str | None:
    return shutil.which("bash")


@pytest.mark.parametrize(
    "last,period,now,overdue",
    [
        (1000, 120, 1000 + 420, False),   # exactly period + 300: not yet
        (1000, 120, 1000 + 421, True),    # one second later: overdue
        (1000, 86400, 1000 + 3600, False),
        (0, 120, 999999, False),          # never fired since boot: not judged
        ("", 120, 999999, False),
    ],
)
def test_timer_overdue(last, period, now, overdue):
    bash = _bash()
    if not bash:
        pytest.skip("bash not available")
    fn = re.search(r"^timer_overdue\(\) \{.*?^\}", WATCHDOG, re.S | re.M)
    assert fn, "timer_overdue() missing from watchdog.sh"
    script = f'{fn.group(0)}\ntimer_overdue "{last}" {period} {now} && echo yes || echo no\n'
    out = subprocess.run([bash, "-c", script], capture_output=True, text=True, timeout=20).stdout.strip()
    assert out == ("yes" if overdue else "no")

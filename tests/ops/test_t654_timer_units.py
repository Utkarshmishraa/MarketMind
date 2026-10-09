"""T-654 (10 Oct 2026): every systemd timer we ship must trigger a unit we also ship.

A timer without Unit= triggers <same-name>.service; aiad-knowledge-intake-offhours.timer had none, so
`systemctl start` failed inside install-suite.sh and the 7da987d deploy rolled back."""
import re
from pathlib import Path

import pytest

UNITS = Path(__file__).resolve().parents[2] / "deploy" / "systemd"
TIMERS = sorted(UNITS.glob("*.timer"))


def shipped(name: str) -> bool:
    return (UNITS / name).exists() or (UNITS / f"{name}.in").exists()


@pytest.mark.parametrize("timer", TIMERS, ids=[t.name for t in TIMERS])
def test_timer_triggers_a_shipped_unit(timer):
    m = re.search(r"^Unit=(\S+)$", timer.read_text(encoding="utf-8"), re.M)
    target = m.group(1) if m else timer.name[: -len(".timer")] + ".service"
    assert shipped(target), f"{timer.name} triggers {target}, which deploy/systemd does not ship"


def test_there_are_timers():
    assert len(TIMERS) >= 5

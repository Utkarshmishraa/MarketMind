"""T-3599 (owner log 14 Nov 2026 15:18): `mm start -NoWait` recreated the running, healthy ideas container (started
15:00:47 by Docker after the WSL restart; the other services were kept) and nothing recorded why: start-desired printed
Run-Docker's restart plan line ("T-1707: recreate ideas (<reason>) ...") but do_start kept its output only on a failure,
and mm.ps1's StartDesired filter dropped "Recreating only: ..." of a mixed-commit start. Now both lines go to
mm-start.log. The fake host of test_t2063 (no Docker, nothing launched). Fails on the old code: no recreate_lines, the
plan line never reached the start log."""
from __future__ import annotations

from pathlib import Path

import test_t2063_rest_and_morning_start as t2063
from test_t2063_rest_and_morning_start import morning  # noqa: F401 - the fixture

rc = t2063.rc
ROOT = Path(__file__).resolve().parents[2]
PLAN = "T-1707: recreate ideas (compose config changed); kept running (same image and config): web, broker, trades."


class PlanHost(t2063.Host):
    def run(self, argv, timeout=3600):
        if list(argv) == rc.START_DESIRED:
            self.commands.append(list(argv))
            return 0, f"[mm] starting from the desired-stack record: 1234567890 (no build)\n  {PLAN}\n  Started\n"
        return super().run(argv, timeout)


def test_the_restart_plan_lines_are_picked_from_the_start_output():
    out = f"noise\n  {PLAN}\n  Recreating only: web; the other services keep their running version.\n  Started"
    assert rc.recreate_lines(out) == [PLAN, "Recreating only: web; the other services keep their running version."]
    assert rc.recreate_lines("") == [] and rc.recreate_lines(None) == []


def test_the_morning_start_records_what_it_recreated_and_why(morning):  # noqa: F811
    host = PlanHost(t2063.at(t2063.MON, 8, 0))
    assert rc.do_start(host, state_dir=morning, wait_login=False) == 0
    assert f"start-desired: {PLAN}" in host.lines
    assert f"start-desired: {PLAN}" in (morning / rc.START_LOG).read_text(encoding="utf-8")


def test_start_desired_passes_the_mixed_commit_line_through():
    src = (ROOT / "scripts" / "mm.ps1").read_text(encoding="utf-8")
    line = next(s for s in src.splitlines() if "Where-Object { $_ -match 'Started|Healthy" in s)
    assert "T-1707" in line and "Recreating only" in line

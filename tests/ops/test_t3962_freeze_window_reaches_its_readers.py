"""T-3962 (19 Nov 2026: System > Storage: "Option chain snapshots 8 sessions, kept 5 + today; the last clean-up was 40 h
ago"): market-data's daily snapshot prune runs only outside the change freeze, and the container was never given the
freeze window (MIA_FREEZE_START / MIA_FREEZE_END, deploy/ops.conf, passed by Run-Docker.ps1). shared.session reads that
as "unknown window: the whole trading day is held", so the prune ran only at 23:59 (the fail-safe end) and was missed on
a day the service stopped before it.

The rule: a container whose code (the modules reachable from its start command) asks the one hold rule
(``change_freeze`` or ``rebuild_in_session_today``) is given both freeze variables in its compose environment.
Fails on the old compose: market-data reads change_freeze (core/market_data/snapshots.py) and had neither variable."""
from __future__ import annotations

import re

from stack_compose import stack_services
from test_compose_env_contract import ROOT, entry_modules, reachable_files, service_env

READS_THE_HOLD = re.compile(r"\b(?:change_freeze|rebuild_in_session_today)\(")
WINDOW = {"MIA_FREEZE_START", "MIA_FREEZE_END"}
OWN_FILES = {"core/shared/session.py"}   # the rule itself


def readers(name: str, service: dict) -> list[str]:
    out = []
    for path in reachable_files(entry_modules(name, service)):
        rel = path.relative_to(ROOT).as_posix()
        if rel not in OWN_FILES and READS_THE_HOLD.search(path.read_text(encoding="utf-8")):
            out.append(rel)
    return sorted(out)


def test_every_container_that_asks_the_hold_rule_is_given_the_freeze_window():
    bad = []
    for name, service in sorted(stack_services().items()):
        if name in ("web", "ai"):   # not Python core code (web) / its own env contract (ai)
            continue
        files = readers(name, service)
        if files and not WINDOW <= service_env(service):
            bad.append((name, sorted(WINDOW - service_env(service)), files[:3]))
    assert not bad, ("a service asks shared.session's hold rule but its compose environment lacks the freeze window, so the "
                     f"whole trading day counts as held: add MIA_FREEZE_START / MIA_FREEZE_END: {bad}")


def test_the_scan_sees_the_readers_that_motivated_it():
    services = stack_services()
    assert any("snapshots.py" in f for f in readers("market-data", services["market-data"]))
    assert readers("ideas", services["ideas"]) and readers("jobs", services["jobs"])

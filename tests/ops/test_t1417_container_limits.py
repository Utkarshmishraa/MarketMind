"""T-1417 (owner 22 Oct 2026: "memory/CPU limits on every container"): every service in deploy/docker/compose.yaml has a
memory and a CPU limit, each about 2x its measured peak (never below the value it had), and the measured peaks of all
containers together leave headroom in the 8 GB WSL VM. Peaks: operational_reports in
local-data/docker/orchestrator-state/orchestrator-observability.sqlite3 (10 459 one-minute samples, 14-22 Oct 2026) and
docker stats (40 samples, 22 Oct 20:40-20:50 IST, after the close); the per-service source is a comment in compose.yaml.
The restart policy stays. No Docker is called."""
import re
from pathlib import Path

import yaml

from stack_compose import stack_services, stack_text   # T-2123: both compose projects

ROOT = Path(__file__).resolve().parents[2]
COMPOSE = ROOT / "deploy" / "docker" / "compose.yaml"
VM_MIB = 8 * 1024          # the owner's WSL VM size (12 CPUs / 8 GB) that holds all eight containers
HEADROOM_MIB = 2 * 1024    # kernel, Docker engine, BuildKit and page cache
# service: (peak MiB, peak CPU % of one core, limit before T-1417 in MiB or None)
PEAKS = {
    "web": (165, 20.6, None),            # docker stats only (CLIENT runtime is not polled)
    "broker": (476, 7.84, None),         # operational_reports SERVER
    "ideas": (2708, 192.68, 2700),   # operational_reports ORCHESTRATOR, AT the old cap
    "trades": (172, 26.3, 192),     # T-3082: docker stats, 6 Nov session (watchdog memory.jsonl)
    "market-data": (327, 70.59, 640),
    "collector": (272, 16.7, None),   # docker stats only (SIGNAL_ENGINE runtime is not polled)
    "jobs": (739, 108.3, 6144),          # docker stats, after the close
    "ai": (143, 8.6, 1024),              # docker stats; 1g was in compose.ai-always.yaml (T-1258)
}
# Not 2x, with the reason (the owner decides a bigger VM or a lower jobs cap): 2x of ideas' 2 708 MiB (5.4 GB) does
# not fit the 8 GB VM next to jobs. Owner, 11 Nov 2026 ("make the heavy processes lighter ... so they do not break our
# system at run time"): jobs is sized by the VM memory budget (tests/ops/test_memory_budget.py), not from its peak (a
# backtest grows to whatever limit it has), and it is the one limit allowed below its old value.
# 19 Nov 2026 (the collector reached its 1g limit in session; owner approved 2 GB live at 09:42 IST): collector 2g is
# 1.4x its measured peak of that morning (1.45 GiB, docker stats 09:43-09:53, warm-up on the old code; the October
# figure in PEAKS above is that table's own dated measurement), not 2x: 2.9 GB does not fit the night VM budget. To
# keep every limit inside that budget ideas went 4096 -> 3584 (1.96x its recorded 1,830 MB peak of 5-19 Nov, watchdog
# memory.jsonl; still above its 2 708 MiB of 22 Oct). Both are checked against tests/ops/test_memory_budget.py.
VM_CAPPED = {"ideas": 3584, "collector": 2048,
             "jobs": 4608}   # jobs: owner 14 Nov 2026 night (dynamic: 4608m idle, 12 GB live for heavy jobs)


def services() -> dict:
    return stack_services()


def mib(value) -> float:
    m = re.fullmatch(r"(\d+(?:\.\d+)?)([mg])", str(value).lower())
    assert m, value
    return float(m.group(1)) * (1024 if m.group(2) == "g" else 1)


def test_every_service_has_a_memory_and_a_cpu_limit_and_keeps_its_restart_policy():
    svc = services()
    assert set(svc) == set(PEAKS), "a new service needs its measured peak here and a limit in compose.yaml"
    for name, s in svc.items():
        assert "mem_limit" in s and "cpus" in s, name
        assert mib(s["mem_limit"]) > 0 and float(s["cpus"]) >= 1.0, name
        # T-3484: the collector is never restarted by Docker (owner rule T-2123); every other service keeps its policy
        assert s.get("restart") == ("no" if name == "collector" else "unless-stopped"), name


def test_each_limit_is_about_twice_the_peak_and_never_below_its_old_value():
    svc = services()
    for name, (peak, cpu, before) in PEAKS.items():
        limit = mib(svc[name]["mem_limit"])
        if before and name != "jobs":   # jobs: the owner's 11 Nov VM budget (VM_CAPPED above)
            assert limit >= before, (name, limit, before)
        if name in VM_CAPPED:
            assert limit == VM_CAPPED[name] and limit > peak, name
        elif before is None or limit > before:   # a new or changed limit is sized from the peak
            assert 1.9 * peak <= limit <= 4 * peak, (name, limit, peak)
        assert float(svc[name]["cpus"]) >= min(4.0, max(1.0, 2 * cpu / 100)), (name, svc[name]["cpus"])


def test_the_measured_peaks_together_leave_headroom_in_the_vm():
    assert sum(p for p, _, _ in PEAKS.values()) <= VM_MIB - HEADROOM_MIB


def test_each_new_limit_names_its_source():
    text = stack_text()
    for name in PEAKS:
        block = re.split(r"\n  [a-z-]+:\n", text.split(f"\n  {name}:\n", 1)[1], maxsplit=1)[0]
        before = block.split("    mem_limit:", 1)[0]
        assert "Peak RSS" in before and ("orchestrator-observability.sqlite3" in before or "docker stats" in before), name

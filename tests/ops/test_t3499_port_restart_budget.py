"""T-3499 (review 13 Nov 2026): port_actions restarted a healthy web container after ONE failed 3 s probe of its
published port, with no counter and no hourly budget (in session too): a Docker Desktop forwarding fault restarted web
every watchdog run and dropped the Desk each time.

Now the same rule as an unhealthy container: READY_FAIL_LIMIT refusing runs in a row before a restart, at most
RESTART_BUDGET restarts of the container per hour (the restarts list decide keeps), then a handover. Fake probe and
rows, fixed clock: no socket, no Docker."""
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("watchdog_t3499", ROOT / "deploy" / "docker" / "watchdog.py")
wd = importlib.util.module_from_spec(spec)
spec.loader.exec_module(wd)

WEB = {"name": "marketmind-prod-web", "service": "web", "status": "running", "health": "healthy"}
T0 = 1_794_546_000.0   # 13 Nov 2026 10:30 IST
RUN_S = 120            # the watchdog's interval


def cycle(state, now, probe, rows=(WEB,)):
    """One watchdog run as run() does it: decide's new state, then port_actions on it."""
    _, new = wd.decide(list(rows), state, now, fail_limit=3, budget=3)
    return wd.port_actions(list(rows), new, now, probe, fail_limit=3, budget=3), new


def test_one_failed_probe_is_a_wait_never_a_restart():
    actions, state = cycle({}, T0, lambda port: False)
    assert [a["action"] for a in actions] == ["wait"]   # old: "restart" on the first refusal
    actions, state = cycle(state, T0 + RUN_S, lambda port: True)   # answering again: the count resets
    assert actions == [] and "web:port" not in state["fails"]


def test_an_always_refusing_port_is_restarted_at_most_the_budget_then_handed_over():
    state, restarts, handovers = {}, 0, 0
    for n in range(30):   # an hour of runs with a port that never answers
        actions, state = cycle(state, T0 + n * RUN_S, lambda port: False)
        restarts += sum(a["action"] == "restart" for a in actions)
        handovers += sum(a["action"] == "handover" for a in actions)
    assert restarts == 3 and handovers > 0   # old: 30 restarts
    assert len(state["restarts"]["web"]) == 3


def test_health_and_port_restarts_share_one_hourly_budget():
    state = {"restarts": {"web": [T0 - 600, T0 - 300, T0 - 100]}, "fails": {"web:port": 2}}
    actions, _ = cycle(state, T0, lambda port: False)
    assert actions[0]["action"] == "handover"
    actions, new = cycle(state, T0 - 600 + wd.HOUR + 1, lambda port: False)   # the oldest left the hour
    assert actions[0]["action"] == "restart" and len(new["restarts"]["web"]) == 3


def test_the_run_passes_the_counters_and_the_budget():
    text = (ROOT / "deploy" / "docker" / "watchdog.py").read_text(encoding="utf-8")
    assert 'port_actions(rows, new_state, now, fail_limit=_int(conf, "READY_FAIL_LIMIT", 3)' in text
    assert 'budget=_int(conf, "RESTART_BUDGET", 3)' in text

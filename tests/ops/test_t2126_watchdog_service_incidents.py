"""T-2126: the host watchdog turns a service problem into ONE incident in service-alerts.json (ideas reports it to
the one alert service as a CRITICAL alert). Old code: no such file; a restart or a failed restart reached only
incidents.jsonl, which nothing turns into an alert. Fake `docker inspect` / `docker restart`, fixed freeze answer, no
Docker. Every row here is SIMULATED."""
import importlib.util
import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("watchdog_t2126", ROOT / "deploy" / "docker" / "watchdog.py")
wd = importlib.util.module_from_spec(spec)
spec.loader.exec_module(wd)
TIER1 = [s["name"] for s in wd.SERVICES if s["tier"] == 1]


def inspect_row(service, health="healthy", status="running"):
    return {"Id": f"id-{service}".ljust(12, "0"), "Name": f"/marketmind-prod-{service}", "RestartCount": 0,
            "Config": {"Image": f"marketmind/{service}:prod", "Labels": {"com.docker.compose.service": service, "com.docker.compose.container-number": "1"}},
            "State": {"Status": status, "StartedAt": "2026-10-28T12:00:00Z", "Health": {"Status": health} if health else None}}


def stack(**over):
    return [over.get(s.replace("-", "_")) or inspect_row(s) for s in TIER1]


def setup(monkeypatch, runs, *, held=False, restart_ok=True):
    monkeypatch.setattr(wd, "inspect_project", lambda: next(runs))
    monkeypatch.setattr(wd.shutil, "disk_usage", lambda p: type("U", (), {"free": 200 * wd.GIB})())
    monkeypatch.setattr(wd, "read_ready", lambda name: {"ready": True, "degraded": []})
    monkeypatch.setattr(wd, "storage_budget", lambda samples, free: {"state": "ok", "samples": 0})
    monkeypatch.setattr(wd, "warm_step", lambda *a, **k: {"action": "none", "reason": "not under test"})
    monkeypatch.setattr(wd, "freeze_now", lambda *a, **k: {"held": held, "start": "08:15" if held else "",
                                                          "end": "15:45" if held else ""})
    calls = []

    def docker(*args, **kwargs):
        calls.append(args)
        assert args[0] == "restart", args                     # the only Docker call under test
        return subprocess.CompletedProcess(args, 0 if restart_ok else 1, "", "" if restart_ok else "boom")
    monkeypatch.setattr(wd, "_docker", docker)
    return calls


def body(root):
    return json.loads((root / "watchdog" / wd.SERVICE_ALERTS_FILE).read_text(encoding="utf-8"))


def test_unhealthy_trades_restarted_is_one_incident_until_healthy(tmp_path, monkeypatch):
    sick = inspect_row("trades", health="unhealthy")
    runs = iter([stack(trades=sick)] * 3 + [stack(trades=inspect_row("trades", health="starting")), stack()])
    calls = setup(monkeypatch, runs)
    wd.run(data_root=tmp_path)                               # unhealthy 1/3: often a slow check, no incident yet
    assert body(tmp_path)["incidents"] == []
    wd.run(data_root=tmp_path)                               # 2/3: the incident opens
    (first,) = body(tmp_path)["incidents"]
    assert first["service"] == "trades" and first["stage"] == "unhealthy" and first["restarted"] is False
    wd.run(data_root=tmp_path)                               # 3/3: the watchdog restarts it
    (inc,) = body(tmp_path)["incidents"]
    assert calls == [("restart", "marketmind-prod-trades")]
    assert inc["id"] == first["id"] and inc["since"] == first["since"]   # one incident, never a second one
    assert inc["stage"] == "restarted" and inc["restarted"] is True and inc["restarted_by"] == "watchdog"
    assert inc["restart_offer"] is True and inc["kind"] == "container"
    wd.run(data_root=tmp_path)                               # starting after the restart: still open
    assert [i["id"] for i in body(tmp_path)["incidents"]] == [first["id"]]
    wd.run(data_root=tmp_path)                               # healthy again: resolved
    assert body(tmp_path)["incidents"] == []


def test_an_unhealthy_collector_is_never_restarted_by_the_watchdog_and_is_one_incident(tmp_path, monkeypatch):
    # T-2123: the collector is changed only by `mm deploy collector` off-market; an unhealthy one is an alert
    sick = inspect_row("collector", health="unhealthy")
    runs = iter([stack(collector=sick)] * 3)
    calls = setup(monkeypatch, runs, held=True, restart_ok=False)
    reads = []
    for _ in range(3):
        wd.run(data_root=tmp_path, stream_reader=lambda name: reads.append(name) or None)
    out = body(tmp_path)
    (inc,) = out["incidents"]
    assert calls == []                                       # no docker restart of the collector, ever
    assert inc["service"] == "collector" and inc["stage"] == "budget_exhausted" and inc["capture"] is True
    assert "never restarts the collector" in inc["reason"] and inc["restart_offer"] is False and out["in_session"] is True
    assert reads == []                                       # an unhealthy collector is not read for its stream


def test_stream_down_in_session_is_its_own_incident_and_ends_when_ticks_return(tmp_path, monkeypatch):
    runs = iter([stack()] * 3)
    setup(monkeypatch, runs, held=True)
    silent = {"session_open": True, "status": "DEGRADED", "reason": "NO_RECENT_TICKS; DISK", "last_tick_age_s": 95.0}
    wd.run(data_root=tmp_path, stream_reader=lambda name: silent)
    (inc,) = body(tmp_path)["incidents"]
    assert inc["kind"] == "stream" and inc["service"] == "collector" and inc["stage"] == "stream_down"
    assert "NO_RECENT_TICKS" in inc["reason"] and "DISK" not in inc["reason"] and inc["restart_offer"] is False
    wd.run(data_root=tmp_path, stream_reader=lambda name: silent)
    assert [i["id"] for i in body(tmp_path)["incidents"]] == [inc["id"]]
    wd.run(data_root=tmp_path, stream_reader=lambda name: {"session_open": True, "status": "READY", "reason": "OK"})
    assert body(tmp_path)["incidents"] == []


def test_stream_actions_only_while_the_engine_says_the_session_is_open():
    rows = [{"service": "collector", "name": "marketmind-prod-collector", "status": "running", "health": "healthy"}]
    closed = {"session_open": False, "reason": "WEBSOCKET_DISCONNECTED"}
    assert wd.stream_actions(rows, lambda n: closed) == []
    assert wd.stream_actions(rows, lambda n: None) == []
    (act,) = wd.stream_actions(rows, lambda n: {"session_open": True, "reason": "WEBSOCKET_RECONNECTING"})
    assert act["action"] == "stream" and "WEBSOCKET_RECONNECTING" in act["reason"]


def test_a_stall_keeps_open_incidents_as_they_were():
    prev = {"trades": {"id": "trades-x", "service": "trades", "kind": "container", "stage": "restarted", "since": "x",
                       "capture": False, "restarted": True}}
    # the stack is not visible (no rows): nothing healthy is seen, so nothing resolves
    assert wd.service_incidents(prev, [], [], "2026-10-28T12:40:00+00:00", in_session=False)["trades"]["id"] == "trades-x"

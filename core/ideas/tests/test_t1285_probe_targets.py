"""T-1285 (live 22 Oct 08:30): the ops board showed Server FAULT and Web FAULT (overall FAULT) because the 60 s probe
called 127.0.0.1:8000 and 127.0.0.1:3000 from inside the decisions container, where nothing listens."""
import asyncio

from ideas.operations import Operations, probe_targets
from ideas.ops_board import CARDS
from ideas.storage import Repository


def test_docker_targets_use_the_compose_service_addresses():
    env = {"SERVER_INTERNAL_URL": "http://broker:8000", "SIGNAL_ENGINE_URL": "http://collector:8005"}
    targets = probe_targets("http://market-data:8004", 8001, "http://trades:8002", env=env, in_docker=True)
    assert targets["SERVER"] == "http://broker:8000/api/runtime"
    assert targets["CLIENT"] == ("http://web:3000/dashboard", {"Host": "127.0.0.1:3000"},   # the web's host guard
                                 "http://web:3000/api/shell/machine")                    # T-3337: its build stamp
    assert targets["SIGNAL_ENGINE"] == "http://collector:8005/health"
    assert targets["INSIGHT"] == "http://market-data:8004/api/runtime" and targets["TRACKER"] == "http://trades:8002/api/runtime"
    assert not any("127.0.0.1:8000" in str(v) or "127.0.0.1:3000/dashboard" == v for v in targets.values())


def test_outside_docker_the_loopback_ports_stay():
    targets = probe_targets("http://127.0.0.1:8004", 8001, None, env={}, in_docker=False)
    assert targets["SERVER"] == "http://127.0.0.1:8000/api/runtime" and "SIGNAL_ENGINE" not in targets


def test_live_signals_card_reads_the_signal_engine_probe():
    assert ("collector", "Collector", "SIGNAL_ENGINE", "SIGNAL_ENGINE") in CARDS


def test_probe_sends_the_named_host_header(tmp_path, monkeypatch):
    seen = []

    class FakeClient:
        def __init__(self, *a, **k): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *a): return False
        async def get(self, url, timeout=None, headers=None):
            seen.append((url, headers))
            import httpx
            return httpx.Response(200, request=httpx.Request("GET", url), json={})

    import ideas.operations as ops_mod
    monkeypatch.setattr(ops_mod.httpx, "AsyncClient", FakeClient)
    ops = Operations(Repository(tmp_path / "ops.db"), {"CLIENT": ("http://web:3000/dashboard", {"Host": "127.0.0.1:3000"})})
    report = asyncio.run(ops.probe())
    assert seen == [("http://web:3000/dashboard", {"Host": "127.0.0.1:3000"})]
    assert report["services"][0]["status"] == "UP"

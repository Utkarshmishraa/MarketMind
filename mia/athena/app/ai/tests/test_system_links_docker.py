"""15 Oct: in Docker the System page showed 1/20 reachable because every probe hit the Athena container's own loopback."""
from __future__ import annotations

import sys
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.controllers import system_controller as sc  # noqa: E402


def _run(monkeypatch, docker: bool):
    seen = []

    def fake_get(url, **kw):
        seen.append(url)
        return httpx.Response(200)
    monkeypatch.setattr(httpx, "get", fake_get)
    if docker:
        monkeypatch.setenv("MARKETMIND_DOCKER_NETWORK", "1")
    else:
        monkeypatch.delenv("MARKETMIND_DOCKER_NETWORK", raising=False)
    return sc.system_links()["items"], seen


def test_docker_probes_use_service_names_and_links_use_this_site(monkeypatch):
    items, seen = _run(monkeypatch, docker=True)
    assert not any("127.0.0.1:3000" in u or "127.0.0.1:8001" in u or "127.0.0.1:8002" in u for u in seen)
    assert "http://aiad:8766/v1/health" in seen   # T-1128: host.docker.internal:8766 refused, so AIAD read DOWN while healthy
    assert "http://orchestrator:8001/health" in seen and "http://host.docker.internal:11434/api/version" in seen
    by = {i["name"]: i for i in items}
    assert by["Dashboard"]["url"] == "/dashboard" and by["Orchestrator"]["url"] == "/orchestrator-ui/"
    assert by["MarketMind server API"]["url"] == "/mia-backend/athena/docs"
    assert by["Project Insight"]["status"] == "NOT_DEPLOYED"
    assert sum(i["status"] == "UP" for i in items) == len(items) - 1


def test_wsl_mode_keeps_loopback_probes(monkeypatch):
    items, seen = _run(monkeypatch, docker=False)
    assert "http://127.0.0.1:8001/health" in seen and all(i["status"] == "UP" for i in items)

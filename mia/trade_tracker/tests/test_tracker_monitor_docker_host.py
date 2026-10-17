"""18 Oct 2026: both Tracker quote monitors refused the Docker service name 'orchestrator' (loopback-only check) and
failed every 2 s since the move to Docker. The configured host is trusted; anything else is still refused."""
from trade_tracker.monitor import trusted_orchestrator


def test_the_configured_docker_service_name_is_trusted(monkeypatch):
    monkeypatch.setenv("ORCHESTRATOR_API_BASE_URL", "http://orchestrator:8001")
    assert trusted_orchestrator("http://orchestrator:8001")


def test_loopback_is_trusted_and_other_hosts_are_refused(monkeypatch):
    monkeypatch.setenv("ORCHESTRATOR_API_BASE_URL", "http://orchestrator:8001")
    monkeypatch.delenv("ORCHESTRATOR_URL", raising=False)
    assert trusted_orchestrator("http://127.0.0.1:8001")
    assert not trusted_orchestrator("http://evil.example:8001")
    assert not trusted_orchestrator("ftp://orchestrator:8001")
    assert not trusted_orchestrator("not a url")


def test_without_configuration_only_loopback(monkeypatch):
    monkeypatch.delenv("ORCHESTRATOR_API_BASE_URL", raising=False)
    monkeypatch.delenv("ORCHESTRATOR_URL", raising=False)
    assert not trusted_orchestrator("http://orchestrator:8001")

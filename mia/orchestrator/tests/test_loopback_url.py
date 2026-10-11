import pytest
from orchestrator.loopback_url import is_internal_service_url, require_loopback

D = "http://127.0.0.1:8004"


@pytest.mark.parametrize("url,expected", [
    ("http://127.0.0.1:8004/", "http://127.0.0.1:8004"),
    ("http://localhost:9999", "http://localhost:9999"),
    ("https://LOCALHOST", "https://LOCALHOST"),
    ("http://[::1]:8005", "http://[::1]:8005"),
    ("http://127.0.0.1", "http://127.0.0.1"),
])
def test_loopback_accepted(url, expected):
    assert require_loopback(url, D) == expected


@pytest.mark.parametrize("url", [
    "http://evil.example", "http://127.0.0.1.evil.example", "http://user@evil/", "http://user:pw@127.0.0.1:8004",
    "http://localhost.evil.example", "ftp://127.0.0.1", "http://[::2]:80", "http://127.0.0.1:notaport", "garbage", "",
])
def test_non_loopback_falls_back(url):
    assert require_loopback(url, D) == D


@pytest.mark.parametrize("url", [
    "http://athena:8000", "http://orchestrator:8001", "http://tracker:8002",
    "http://insight-data:8004", "http://collector:8005", "http://signal-engine:8005",
    "http://aiad-api:8766",
])
def test_exact_compose_service_origins_are_allowed_only_on_docker_network(monkeypatch, url):
    monkeypatch.delenv("MARKETMIND_DOCKER_NETWORK", raising=False)
    assert not is_internal_service_url(url)
    assert require_loopback(url, D) == D

    monkeypatch.setenv("MARKETMIND_DOCKER_NETWORK", "1")
    assert is_internal_service_url(url)
    assert require_loopback(url, D) == url


@pytest.mark.parametrize("url", [
    "http://evil:8001", "http://tracker:8001", "https://tracker:8002", "http://user@tracker:8002",
    "http://tracker:8002/api", "http://tracker:8002/?x=1", "http://tracker.evil:8002",
])
def test_compose_mode_still_rejects_non_service_origins(monkeypatch, url):
    monkeypatch.setenv("MARKETMIND_DOCKER_NETWORK", "1")
    assert not is_internal_service_url(url)
    assert require_loopback(url, D) == D


def test_warning_logged_once_without_url(caplog):
    with caplog.at_level("WARNING"):
        require_loopback("http://user:secret@evil/", D, "T_ONCE")
        require_loopback("http://user:secret@evil/", D, "T_ONCE")
    assert len(caplog.records) == 1 and "secret" not in caplog.text and "evil" not in caplog.text

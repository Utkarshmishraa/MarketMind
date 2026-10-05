"""T-089: research URL fetching is limited to public https hosts; Athena refuses cross-site writes."""
import socket
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

REPO_ROOT = Path(__file__).resolve().parents[3]
AI_APP_ROOT = Path(__file__).resolve().parents[1]
for candidate in (REPO_ROOT, AI_APP_ROOT):
    if str(candidate) not in sys.path:
        sys.path.insert(0, str(candidate))

from src.app_factory import create_app  # noqa: E402
from src.services import company_research_service as crs  # noqa: E402


def _resolve_to(monkeypatch, address):
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: [(socket.AF_INET, 1, 6, "", (address, 443))])


@pytest.mark.parametrize("url,address", [
    ("http://example.com/a", "93.184.216.34"),          # not https
    ("https://localhost/a", "127.0.0.1"),
    ("https://metadata.internal/x", "169.254.169.254"),
    ("https://intranet.example/x", "10.0.0.5"),
    ("https://user:pw@example.com/x", "93.184.216.34"),
])
def test_local_private_and_plain_http_urls_are_refused(monkeypatch, url, address):
    _resolve_to(monkeypatch, address)
    with pytest.raises(ValueError):
        crs._public_https_url(url)


def test_public_https_url_is_allowed(monkeypatch):
    _resolve_to(monkeypatch, "93.184.216.34")
    assert crs._public_https_url("https://www.nseindia.com/a") == "https://www.nseindia.com/a"


def test_athena_refuses_cross_site_writes_but_not_its_own_ui(monkeypatch, tmp_path):
    from src.controllers import session_controller
    monkeypatch.setattr(session_controller, "_base_dir", lambda: tmp_path / "session")
    client = TestClient(create_app())
    assert client.post("/session/notes", json={"text": "SIMULATED"}, headers={"Origin": "https://evil.example"}).status_code == 403
    assert client.post("/session/confirm", json={"step": "health_check"},
                       headers={"Origin": "http://127.0.0.1:3000"}).status_code != 403


def test_dns_rebinding_cannot_reach_a_private_address(monkeypatch):
    """Codex review of T-089: a host that resolves public first and private next must never be connected to."""
    import socket

    from src.services import company_research_service as crs

    answers = iter(["93.184.216.34", "127.0.0.1", "127.0.0.1"])
    monkeypatch.setattr(socket, "getaddrinfo",
                        lambda host, port, **_k: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (next(answers), port))])
    with pytest.raises(ValueError, match="private or local"):
        crs._pinned_request("https://rebind.example/doc")


def test_pinned_request_connects_to_the_verified_ip_with_the_real_name(monkeypatch):
    import socket

    from src.services import company_research_service as crs

    monkeypatch.setattr(socket, "getaddrinfo",
                        lambda host, port, **_k: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))])
    url, headers, extensions = crs._pinned_request("https://docs.example.com:8443/a?b=1")
    assert url == "https://93.184.216.34:8443/a?b=1"
    assert headers == {"Host": "docs.example.com:8443"} and extensions == {"sni_hostname": "docs.example.com"}


class _FakeStream:
    is_redirect = False
    status_code = 200
    headers = {"content-type": "text/plain"}
    request = None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def raise_for_status(self):
        return None

    def iter_bytes(self):
        yield b"slow"
        yield b"drip"


def _fake_client_factory(seen):
    class _Client:
        def __init__(self, **kwargs):
            seen.update(kwargs)

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def stream(self, *a, **k):
            return _FakeStream()

    return _Client


def test_document_fetch_ignores_proxy_environment(monkeypatch):
    """F-8: HTTPS_PROXY must not route the fetch around the pinned, verified address."""
    seen: dict = {}
    _resolve_to(monkeypatch, "93.184.216.34")
    monkeypatch.setattr(crs.httpx, "Client", _fake_client_factory(seen))
    monkeypatch.setattr(crs.httpx, "Response", lambda status, headers=None, content=b"", request=None: type(
        "R", (), {"headers": headers or {}, "text": content.decode()})())
    text, _ = crs._fetch_url_text("https://example.com/doc.txt")
    assert seen["trust_env"] is False and seen["follow_redirects"] is False
    assert text == "slowdrip"


def test_document_fetch_has_a_wall_clock_deadline(monkeypatch):
    """F-8: a slow-drip body cannot hold the worker for longer than the overall deadline."""
    _resolve_to(monkeypatch, "93.184.216.34")
    monkeypatch.setattr(crs.httpx, "Client", _fake_client_factory({}))
    monkeypatch.setattr(crs, "_DOC_FETCH_DEADLINE_SECONDS", -1.0)
    with pytest.raises(ValueError, match="time limit"):
        crs._fetch_url_text("https://example.com/doc.txt")

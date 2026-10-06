import pytest
from orchestrator.loopback_url import require_loopback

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


def test_warning_logged_once_without_url(caplog):
    with caplog.at_level("WARNING"):
        require_loopback("http://user:secret@evil/", D, "T_ONCE")
        require_loopback("http://user:secret@evil/", D, "T_ONCE")
    assert len(caplog.records) == 1 and "secret" not in caplog.text and "evil" not in caplog.text

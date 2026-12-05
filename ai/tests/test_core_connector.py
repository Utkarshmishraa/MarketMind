import json

import httpx
import pytest

from aiad.intelligence.connectors.core import (
    MAX_RESPONSE_BYTES,
    ConnectorError,
    CoreConnector,
    validate_base_url,
)

IDEA = {"idea_id": "i-1", "symbol": "NIFTY", "status": "OPEN", "events": []}


def connector(handler):
    return CoreConnector("http://127.0.0.1:8001", transport=httpx.MockTransport(handler))


def ok(body, status=200):
    return httpx.Response(status, content=json.dumps(body).encode(), headers={"content-type": "application/json"})


# ---- the URL is operator configuration, but still constrained ----

@pytest.mark.parametrize("url", ["http://127.0.0.1:8001", "http://localhost:8001", "http://[::1]:8001",
                                 "http://10.0.0.5:8001", "http://172.20.0.2:8001", "http://192.168.1.10:8001",
                                 "https://127.0.0.1:8001", "http://ideas:8001"])
def test_loopback_and_private_urls_are_accepted(url):
    assert validate_base_url(url) == url


@pytest.mark.parametrize("url", ["http://8.8.8.8:8001", "http://example.com", "http://mia.internal:8001",
                                 "http://decisions.example.com:8001", "http://Decisions_1:8001",
                                 "ftp://127.0.0.1", "file:///etc/passwd", "http://user:pw@127.0.0.1:8001",
                                 "http://127.0.0.1:8001/admin", "http://127.0.0.1:8001?x=1", "http://", "127.0.0.1"])
def test_public_hosts_dns_names_credentials_paths_and_other_schemes_are_refused(url):
    with pytest.raises(ConnectorError):
        validate_base_url(url)


def test_the_url_can_come_from_the_environment(monkeypatch):
    monkeypatch.setenv("AI_CORE_URL", "http://10.1.2.3:9000")
    assert CoreConnector().base_url == "http://10.1.2.3:9000"
    monkeypatch.setenv("AI_CORE_URL", "http://evil.example")
    with pytest.raises(ConnectorError):
        CoreConnector()
    monkeypatch.delenv("AI_CORE_URL")
    monkeypatch.setenv("AIAD_MIA_URL", "http://10.1.2.3:9000")
    assert CoreConnector().base_url == "http://10.1.2.3:9000"


# ---- it can only GET a fixed allowlist ----

def test_only_get_and_only_allowlisted_paths():
    methods = []

    def handler(request):
        methods.append((request.method, request.url.path))
        return ok({"items": []})

    c = connector(handler)
    for path in ("/api/ideas/refresh", "/api/ideas/replay/day", "/api/ideas/ban-list", "/../etc", "/"):
        with pytest.raises(ConnectorError):
            c._get(path)
    c.ideas("live", 5)
    assert methods == [("GET", "/api/ideas/list")]  # nothing else ever left the process


def test_the_reads_of_the_deleted_market_routes_are_no_longer_allowed():
    """T-2458: /v1/market/* is deleted; its reads (NIFTY context, history, paper trades, personal summary, test
    mode) are no longer on the allowlist, and their methods are gone."""
    c = connector(lambda r: ok({}))
    for path in ("/api/ideas/nifty-context", "/api/ideas/history", "/api/ideas/paper-trades",
                 "/api/ideas/personal/summary", "/api/ideas/test-mode", "/api/ideas/status", "/api/ideas/decision"):
        with pytest.raises(ConnectorError):
            c._get(path)
    for gone in ("latest_nifty_context", "decision_history", "session_decisions", "session_ideas", "personal_summary",
                 "paper_trades", "latest_decision"):
        assert not hasattr(CoreConnector, gone), gone


def test_no_credentials_or_cookies_are_sent():
    seen = {}

    def handler(request):
        seen.update(dict(request.headers))
        return ok({"items": [IDEA]})

    connector(handler).ideas()
    assert not {"authorization", "cookie", "x-aiad-token"} & set(seen)


# ---- hostile or broken upstream behavior ----

def test_failures_become_short_safe_messages():
    secret_body = "traceback token=abc123abc123abc123 C:/secret/path"

    def make(h):
        return connector(h).ideas

    with pytest.raises(ConnectorError) as e:
        make(lambda r: httpx.Response(500, text=secret_body))()
    assert str(e.value) == "The ideas service returned HTTP 500" and "abc123" not in str(e.value)
    with pytest.raises(ConnectorError, match="not JSON"):
        make(lambda r: httpx.Response(200, text=secret_body))()

    def refuse(request):
        raise httpx.ConnectError("boom: token=abc123abc123abc123")

    with pytest.raises(ConnectorError) as e2:
        make(refuse)()
    assert str(e2.value) == "The ideas service is not reachable" and "abc123" not in str(e2.value)

    def slow(request):
        raise httpx.ReadTimeout("slow")

    with pytest.raises(ConnectorError, match="in time"):
        make(slow)()


def test_redirects_are_not_followed():
    calls = []

    def handler(request):
        calls.append(str(request.url.copy_with(query=None)))
        return httpx.Response(302, headers={"location": "http://169.254.169.254/latest/meta-data"})

    with pytest.raises(ConnectorError, match="HTTP 302"):
        connector(handler).ideas()
    assert calls == ["http://127.0.0.1:8001/api/ideas/list"]


def test_oversized_responses_are_cut_off():
    big = b"[" + b"1," * (MAX_RESPONSE_BYTES // 2 + 10) + b"1]"
    with pytest.raises(ConnectorError, match="larger"):
        connector(lambda r: httpx.Response(200, content=big)).ideas()


def test_health_reports_unreachable_instead_of_raising():
    def refuse(request):
        raise httpx.ConnectError("no")

    assert connector(refuse).health() == {"reachable": False, "detail": "The ideas service is not reachable"}
    assert connector(lambda r: ok({"status": "ok"})).health() == {"reachable": True, "status": "ok"}


# ---- everything pulled is validated ----

def test_ideas_with_credentials_inside_are_dropped_not_forwarded():
    dirty = {**IDEA, "idea_id": "i-2", "source": {"access_token": "abc123"}}
    got = connector(lambda r: ok({"items": [IDEA, dirty, "junk"]})).ideas()
    assert [i["idea_id"] for i in got] == ["i-1"]
    with pytest.raises(ConnectorError, match="unexpected shape"):
        connector(lambda r: ok({"items": "nope"})).ideas()


def test_an_idea_review_is_read_from_its_own_path():
    seen = []

    def handler(request):
        seen.append(request.url.path)
        return ok({"idea_id": "i-1", "review": {}})

    assert connector(handler).idea_review("i-1")["idea_id"] == "i-1"
    assert seen == ["/api/ideas/list/i-1/review"]

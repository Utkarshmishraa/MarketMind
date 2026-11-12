"""System links: every part of MarketMind listed with a server-side check (no network: checks stubbed)."""
import sys
from pathlib import Path

import httpx
from fastapi.testclient import TestClient

AI_APP_ROOT = Path(__file__).resolve().parents[1]
for candidate in (AI_APP_ROOT,):
    if str(candidate) not in sys.path:
        sys.path.insert(0, str(candidate))

from src.app_factory import create_app  # noqa: E402


def test_links_cover_mia_aiad_and_local_ai_with_status(monkeypatch):
    def fake_get(url, **_):
        if "11434" in url:
            raise httpx.ConnectError("down")
        return httpx.Response(401 if "8766" in url else 200, request=httpx.Request("GET", url))
    monkeypatch.setattr(httpx, "get", fake_get)
    items = TestClient(create_app()).get("/system/links").json()["items"]
    by_name = {i["name"]: i for i in items}
    assert {"MarketMind", "Service APIs", "AI", "Local AI"} == {i["group"] for i in items}
    assert by_name["AI"]["url"].endswith(":3000/ai") and by_name["AI"]["status"] == "UP"
    assert by_name["News & knowledge"]["url"].endswith(":3000/news?tab=knowledge")
    assert by_name["AI service API"]["status"] == "UP"  # 401 = running, needs a token
    assert by_name["Ollama"]["status"] == "DOWN"
    assert "Insight original (compare)" not in by_name
    assert all(":4174" not in item["url"] for item in items)


def _web_redirect_sources() -> set[str]:
    """The paths the web app redirects elsewhere, read, never typed: the one route table's `redirects`
    (core/web/lib/front-door-routes.json; next.config.js redirects() returns them since T-1575)."""
    import json
    table = json.loads((AI_APP_ROOT.parents[0] / "web" / "lib" / "front-door-routes.json").read_text(encoding="utf-8"))
    sources = {s for r in table["redirects"] for s in r["sources"] if ":" not in s}
    return sources - {r["destination"] for r in table["redirects"]}


def test_system_links_name_no_retired_or_redirecting_screen():
    """T-1277: the AIAD web app (:3100, T-1225) and /session, /batches are retired; a row for them reads DOWN or
    lands on another page. Every web-app row must be a page that answers itself, never a redirect source."""
    from urllib.parse import urlparse

    from src.controllers.system_controller import DOCKER_PROBE_HOSTS, SYSTEM_LINKS
    redirects = _web_redirect_sources()
    assert {"/session", "/batches", "/chat", "/ai/news"} <= redirects   # the reader still sees next.config.js (T-1403: /news is a page)
    assert "/ai" not in redirects   # T-3409: /ai is the AI page again (it was System > AI)
    for group, name, url, probe, _ in SYSTEM_LINKS:
        for target in (url, probe):
            parsed = urlparse(target)
            assert parsed.port != 3100, f"{name} points at the retired AI service web app: {target}"
            if parsed.port == 3000:
                assert parsed.path.rstrip("/") not in redirects, f"{name} probes a redirecting page: {target}"
    assert not any(":3100" in host or ":3100" in svc for host, svc in DOCKER_PROBE_HOSTS.items())
    names = {n for _, n, _, _, _ in SYSTEM_LINKS}
    assert {"AI", "News & knowledge"} <= names and not names & {"Session control", "Batch jobs", "Chat", "Requests"}

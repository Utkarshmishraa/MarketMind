"""System links: every part of MarketMind listed with a server-side check (no network: checks stubbed)."""
import sys
from pathlib import Path

import httpx
from fastapi.testclient import TestClient

REPO_ROOT = Path(__file__).resolve().parents[3]
AI_APP_ROOT = Path(__file__).resolve().parents[1]
for candidate in (REPO_ROOT, AI_APP_ROOT):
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
    assert {"MIA", "MIA APIs", "AIAD", "Local AI"} == {i["group"] for i in items}
    assert by_name["Requests"]["url"].endswith("/?tab=requests") and by_name["Requests"]["status"] == "UP"
    assert by_name["AIAD API"]["status"] == "UP"  # 401 = running, needs a token
    assert by_name["Ollama"]["status"] == "DOWN"
    assert "Insight original (compare)" not in by_name
    assert all(":4174" not in item["url"] for item in items)

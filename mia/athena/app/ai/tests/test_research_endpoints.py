import sys
from pathlib import Path

from fastapi.testclient import TestClient


REPO_ROOT = Path(__file__).resolve().parents[3]
AI_APP_ROOT = Path(__file__).resolve().parents[1]
for candidate in (REPO_ROOT, AI_APP_ROOT):
    if str(candidate) not in sys.path:
        sys.path.insert(0, str(candidate))


from src.app_factory import create_app  # noqa: E402


def test_research_flow_endpoints(monkeypatch, tmp_path):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "news.db"))
    monkeypatch.setenv("ENABLE_TICKER_SCANNER", "0")
    app = create_app()
    client = TestClient(app)

    profile_response = client.post(
        "/research/company/INFY/profile",
        json={
            "companyName": "Infosys Ltd",
            "sector": "IT",
            "industry": "Software Services",
            "businessSummary": "Digital transformation services and consulting.",
            "products": ["Finacle"],
            "competitors": ["TCS", "WIPRO"],
            "management": ["CEO"],
            "metadata": {"country": "IN"},
        },
    )
    assert profile_response.status_code == 200
    assert profile_response.json()["symbol"] == "INFY"

    ingest_response = client.post(
        "/research/company/INFY/documents",
        json={
            "sourceType": "investor_presentation",
            "sourceName": "Infosys IR",
            "title": "Q1 investor deck",
            "body": "Revenue grew 12.2%. Margin improved by 90 bps. Guidance maintained.",
            "publishedAt": "2026-08-02T00:00:00+00:00",
            "metadata": {"quarter": "Q1FY27"},
        },
    )
    assert ingest_response.status_code == 200
    assert ingest_response.json()["documentId"]

    ask_response = client.get("/research/company/INFY/ask?q=What happened to margins?")
    assert ask_response.status_code == 200
    ask_payload = ask_response.json()
    assert ask_payload["symbol"] == "INFY"
    assert ask_payload["citations"]

    overview_response = client.get("/research/company/INFY")
    assert overview_response.status_code == 200
    overview_payload = overview_response.json()
    assert overview_payload["symbol"] == "INFY"
    assert overview_payload["profile"]["companyName"] == "Infosys Ltd"
    assert overview_payload["documentCoverage"]["count"] >= 1

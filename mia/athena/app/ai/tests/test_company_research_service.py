import sys
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[3]
AI_APP_ROOT = Path(__file__).resolve().parents[1]
for candidate in (REPO_ROOT, AI_APP_ROOT):
    if str(candidate) not in sys.path:
        sys.path.insert(0, str(candidate))


from src.services import company_research_service  # noqa: E402


def test_research_document_ingest_and_ask(monkeypatch, tmp_path):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "news.db"))
    from fake_aiad import install

    install(monkeypatch)
    company_research_service.ensure_research_schema()

    ingested = company_research_service.ingest_company_document(
        symbol="INFY",
        source_type="quarterly_result",
        source_name="NSE",
        title="Infosys Q1 FY27 results and guidance",
        body=(
            "Infosys reported revenue growth of 15.2% year on year. "
            "PAT increased 18.4%. Management guided stable margins for H2."
        ),
        url="",
        published_at="2026-08-01T00:00:00+00:00",
        metadata={"period": "Q1FY27"},
    )
    assert ingested["documentId"]
    assert ingested["chunkCount"] >= 1
    assert "percentages" in ingested["entityFacts"]

    answer = company_research_service.ask_company("INFY", "What changed in PAT and revenue?", limit=3)
    assert answer["symbol"] == "INFY"
    assert answer["confidence"] >= 0
    assert answer["citations"]


def test_fundamental_score_has_weighted_subscores(monkeypatch, tmp_path):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "news.db"))
    company_research_service.ensure_research_schema()

    company_research_service.upsert_fundamental_snapshot(
        "INFY",
        {
            "periodEnd": "2025-12-31",
            "revenue": 1000.0,
            "pat": 200.0,
            "roe": 18.0,
            "roce": 22.0,
            "debtToEquity": 0.2,
            "operatingMargin": 21.0,
            "promoterHolding": 12.0,
            "fiiHolding": 31.0,
            "diiHolding": 27.0,
            "metadata": {},
        },
    )
    payload = company_research_service.upsert_fundamental_snapshot(
        "INFY",
        {
            "periodEnd": "2026-03-31",
            "revenue": 1180.0,
            "pat": 244.0,
            "roe": 19.0,
            "roce": 24.0,
            "debtToEquity": 0.18,
            "operatingMargin": 22.5,
            "promoterHolding": 12.1,
            "fiiHolding": 31.8,
            "diiHolding": 27.9,
            "metadata": {},
        },
    )
    score = payload["score"]
    assert payload["symbol"] == "INFY"
    assert len(payload["snapshots"]) == 2
    assert score["overall"] > 0
    assert score["coverage"] > 0
    assert score["checks"]


def test_get_evidence_coverage_reflects_ingested_data(monkeypatch, tmp_path):
    """
    After ingesting a fundamental snapshot and a management document, the
    evidence coverage for that symbol must show Partial/Complete for those
    layers instead of all-Pending.
    """
    monkeypatch.setenv("DB_PATH", str(tmp_path / "news.db"))
    company_research_service.ensure_research_schema()

    # Ingest a fundamental snapshot (fills revenue, pat, roe, roce, D/E, margin, promoter/FII/DII)
    company_research_service.upsert_fundamental_snapshot(
        "TESTCO",
        {
            "periodEnd": "2026-03-31",
            "revenue": 500.0,
            "pat": 80.0,
            "roe": 15.0,
            "roce": 18.0,
            "debtToEquity": 0.3,
            "operatingMargin": 16.0,
            "promoterHolding": 55.0,
            "fiiHolding": 12.0,
            "diiHolding": 8.0,
            "metadata": {},
        },
    )

    # Ingest a transcript document
    company_research_service.ingest_company_document(
        symbol="TESTCO",
        source_type="transcript",
        source_name="BSE",
        title="TESTCO Q4 FY26 earnings call",
        body="Management expects double-digit growth in H1 FY27. Margins to expand.",
        url="",
        published_at="2026-05-01T00:00:00+00:00",
        metadata={},
    )

    # Patch the decision_evidence_service imports to avoid DB dependency on live tables
    monkeypatch.setattr(
        "src.services.decision_evidence_service.get_news_evidence",
        lambda _symbol: None,
        raising=False,
    )
    monkeypatch.setattr(
        "src.services.decision_evidence_service.get_market_evidence",
        lambda: None,
        raising=False,
    )

    coverage = company_research_service.get_evidence_coverage("TESTCO")
    layer_map = {item["layer"]: item for item in coverage}

    # Technical must always be Complete
    assert layer_map["Technical"]["completion"] == 100

    # Fundamentals: 6 of 7 financial fields filled (no eps) → 86%
    assert layer_map["Fundamentals"]["completion"] >= 85
    assert layer_map["Fundamentals"]["status"] in ("available", "partial")

    # Ownership: all 3 holding fields filled → 100%
    assert layer_map["Ownership"]["completion"] == 100

    # Management commentary: 1 transcript → completion > 0
    assert layer_map["Management commentary"]["completion"] > 0

    # Empty symbol → returns empty list gracefully
    empty = company_research_service.get_evidence_coverage("")
    assert empty == []

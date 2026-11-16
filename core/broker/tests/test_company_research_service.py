import sys
from pathlib import Path


AI_APP_ROOT = Path(__file__).resolve().parents[1]
for candidate in (AI_APP_ROOT,):
    if str(candidate) not in sys.path:
        sys.path.insert(0, str(candidate))


from src.services import company_research_service  # noqa: E402


def test_get_evidence_coverage_reflects_ingested_data(monkeypatch, tmp_path):
    """
    With a fundamental snapshot and a management document stored, the
    evidence coverage for that symbol must show Partial/Complete for those
    layers instead of all-Pending.
    """
    monkeypatch.setenv("DB_PATH", str(tmp_path / "news.db"))
    company_research_service.ensure_research_schema()

    # Seed one fundamental snapshot (revenue, pat, roe, roce, D/E, margin, promoter/FII/DII; no eps) and one transcript
    from src.services.wealth_db import connect_db

    with connect_db(company_research_service._db_path()) as conn:
        conn.execute(
            "INSERT INTO research_fundamental_snapshots (symbol, period_end, revenue, pat, eps, roe, roce, debt_to_equity, "
            "operating_margin, promoter_holding, fii_holding, dii_holding, metadata_json, updated_at) "
            "VALUES ('TESTCO', '2026-03-31', 500.0, 80.0, NULL, 15.0, 18.0, 0.3, 16.0, 55.0, 12.0, 8.0, '{}', '2026-05-01')")
        conn.execute(
            "INSERT INTO research_documents (symbol, document_id, source_type, source_name, source_key, title, created_at, "
            "updated_at, published_at) VALUES ('TESTCO', 'doc-1', 'transcript', 'BSE', 'k1', 'TESTCO Q4 FY26 earnings call', "
            "'2026-05-01', '2026-05-01', '2026-05-01T00:00:00+00:00')")
        conn.commit()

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

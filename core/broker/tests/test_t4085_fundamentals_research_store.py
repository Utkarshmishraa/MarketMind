"""T-4085: the Position Intelligence fundamentals come from the research store's filed figures, never from a
third-party finance site. Old code: holding_analysis_service._load_fundamentals read Yahoo's .info through yfinance
(trailing PE, analyst targets, beta, governance scores) and the checks read those keys."""
from __future__ import annotations

from src.services import company_research_service as crs
from src.services import position_intelligence as pi
from src.services.decision_evidence_service import get_ownership_evidence
from src.services.wealth_db import connect_db


def _seed(rows, profile=None):
    with connect_db(crs._db_path()) as conn:
        for period, revenue, pat, roe, de, margin, promoter, fii, dii in rows:
            conn.execute(
                "INSERT INTO research_fundamental_snapshots (symbol, period_end, revenue, pat, eps, roe, roce, "
                "debt_to_equity, operating_margin, promoter_holding, fii_holding, dii_holding, metadata_json, updated_at) "
                "VALUES ('TESTCO', ?, ?, ?, NULL, ?, NULL, ?, ?, ?, ?, ?, '{}', '2026-06-01')",
                (period, revenue, pat, roe, de, margin, promoter, fii, dii))
        if profile:
            conn.execute("INSERT INTO research_company_profiles (symbol, company_name, sector, industry, updated_at) "
                         "VALUES ('TESTCO', 'Test Co', ?, ?, '2026-06-01')", profile)
        conn.commit()


def test_latest_fundamentals_reads_filed_figures_and_growth_on_the_year_ago_row(monkeypatch, tmp_path):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "news.db"))
    crs.ensure_research_schema()
    _seed([("2026-03-31", 600.0, 90.0, 16.0, 0.4, 20.0, 55.0, 12.0, 8.0),
           ("2026-01-31", 100.0, 10.0, 5.0, 1.0, 5.0, 50.0, 1.0, 1.0),    # not a year before: ignored for growth
           ("2025-03-31", 500.0, 60.0, 14.0, 0.5, 18.0, 55.0, 11.0, 8.0)],
          profile=("Industrials", "CAPITAL GOODS"))
    f = crs.latest_fundamentals("testco")
    assert f["source"] == "research_store" and f["periodEnd"] == "2026-03-31"
    assert f["roePct"] == 16.0 and f["debtToEquity"] == 0.4 and f["operatingMarginPct"] == 20.0
    assert f["profitMarginPct"] == 15.0
    assert f["revenueGrowthPct"] == 20.0 and f["earningsGrowthPct"] == 50.0
    assert f["promoterHoldingPct"] == 55.0 and f["institutionalHoldingPct"] == 20.0
    assert f["industry"] == "CAPITAL GOODS"
    assert not any(k in f for k in ("trailingPE", "beta", "targetMeanPrice", "recommendationKey"))


def test_no_growth_without_a_year_ago_row_and_none_without_any_row(monkeypatch, tmp_path):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "news.db"))
    crs.ensure_research_schema()
    assert crs.latest_fundamentals("TESTCO") is None
    _seed([("2026-03-31", 600.0, 90.0, 16.0, 0.4, 20.0, 55.0, 12.0, 8.0)])
    f = crs.latest_fundamentals("TESTCO")
    assert "revenueGrowthPct" not in f and "earningsGrowthPct" not in f


def test_checks_say_no_data_for_what_the_store_does_not_hold_and_never_show_a_multiple_or_analyst_view():
    checks = pi._fundamental_checks(None, 100.0)
    assert {c["id"] for c in checks} == {"roe", "rev_growth", "earn_growth", "debt", "margin"}
    assert all(c["verdict"] == "na" for c in checks)
    filled = {c["id"]: c for c in pi._fundamental_checks(
        {"roePct": 16.0, "revenueGrowthPct": -3.0, "debtToEquity": 2.0, "profitMarginPct": 2.0}, 100.0)}
    assert filled["roe"]["verdict"] == "bullish" and filled["rev_growth"]["verdict"] == "bearish"
    assert filled["debt"]["verdict"] == "caution" and filled["margin"]["verdict"] == "caution"
    assert filled["earn_growth"]["verdict"] == "na"


def test_ownership_evidence_reads_the_filed_shareholding():
    assert get_ownership_evidence({"roePct": 12.0}) is None
    ev = get_ownership_evidence({"promoterHoldingPct": 55.0, "institutionalHoldingPct": 20.0})
    assert ev["promoterPct"] == 55.0 and ev["institutionalPct"] == 20.0 and ev["completion"] == 100


def test_no_bars_says_kite_not_logged_in_apart_from_kite_has_no_bars(monkeypatch):
    from src.services import data_fetcher
    from src.services import holding_analysis_service as has

    monkeypatch.setattr(has, "_load_candles", lambda *a, **k: [])
    monkeypatch.setattr(data_fetcher, "_kite_logged_in", lambda: False)
    assert "not logged in" in has.get_holding_analysis("TCS")["error"]
    monkeypatch.setattr(data_fetcher, "_kite_logged_in", lambda: True)
    err = has.get_holding_analysis("TCS")["error"]
    assert "not logged in" not in err and "has no day bars" in err

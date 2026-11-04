"""R11-20 (T-2715): evidence coverage says each failed evidence read in the log (error type only) instead of swallowing
it; the layers keep the same answer (research scores, or "Pending data" when no evidence was read)."""

from __future__ import annotations

import logging

from src.services import company_research_service as crs


class _Boom(RuntimeError):
    pass


def _boom(*_args, **_kwargs):
    raise _Boom("raw body token=abc")


def test_failed_evidence_reads_are_logged_and_layers_stay_pending(monkeypatch, tmp_path, caplog):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "news.db"))
    crs.ensure_research_schema()
    for name in ("get_ownership_evidence", "get_governance_evidence", "get_news_evidence", "get_market_evidence"):
        monkeypatch.setattr(f"src.services.decision_evidence_service.{name}", _boom, raising=False)
    caplog.set_level(logging.WARNING, logger=crs.__name__)

    coverage = crs.get_evidence_coverage("NOSUCHCO", fundamentals={"trailingPE": 20.0})
    layers = {item["layer"]: item for item in coverage}

    assert "evidence coverage: ownership evidence failed: _Boom" in caplog.text
    assert "evidence coverage: governance evidence failed: _Boom" in caplog.text
    assert "evidence coverage: news / market / management evidence failed: _Boom" in caplog.text
    assert "token" not in caplog.text
    assert layers["Ownership"]["completion"] == 0
    assert layers["Management commentary"]["status"] == "pending_data"

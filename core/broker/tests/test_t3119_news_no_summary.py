"""T-3119: /news no longer carries the retired uncited summary; a story's computed lines stay, marked as no model's."""
from __future__ import annotations

from src.dto.news_dto import AiAnalysis, AiPreview
from src.services.news_reader import source_preview


def test_the_preview_is_computed_lines_only():
    preview = source_preview(["Economic Times", "Moneycontrol"])
    assert set(preview) == {"model", "runId", "keyTakeaways"} and preview["model"] == "NOT_RUN"
    assert "2 sources" in preview["keyTakeaways"][0]


def test_the_contracts_have_no_summary_fields():
    assert not {"status", "provider", "summary", "summarisedAt"} & set(AiPreview.model_fields)
    assert not {"provider", "summary"} & set(AiAnalysis.model_fields)

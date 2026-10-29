"""T-2151: /news serves AIAD's real AI summary of a story with its provider and model, or an honest 'not summarised
yet'. Old code: aiPreview.model was hard-coded NOT_RUN for every story, a summary or not. MOCKED AIAD stories."""
from src.dto.news_dto import NewsItem
from src.services import news_reader

STORY = {"dedup_key": "a" * 32, "source_id": "et-markets", "title": "RBI keeps repo rate unchanged",
         "summary": "Source text.", "published_at": "2026-10-29T09:00:00+00:00", "region": "IN",
         "provenance": {"sources": ["Economic Times"], "display_sources": ["Economic Times"], "source_count": 1}}


def test_a_summarised_story_carries_the_summary_provider_and_model():
    item = news_reader.to_legacy_item({**STORY, "ai_summary": {
        "text": "The RBI held its policy rate.", "provider": "local", "model": "qwen3:8b",
        "created_at": "2026-10-29T10:45:00+00:00", "withheld": False}})
    preview = NewsItem(**item).model_dump()["aiPreview"]
    assert preview["model"] == "qwen3:8b" and preview["model"] != "NOT_RUN"
    assert preview["provider"] == "local" and preview["status"] == "SUMMARISED"
    assert preview["summary"] == "The RBI held its policy rate." and preview["keyTakeaways"][0] == preview["summary"]
    assert preview["summarisedAt"] == "2026-10-29T10:45:00+00:00"


def test_an_unsummarised_story_says_so_and_invents_nothing():
    for story in (STORY, {**STORY, "ai_summary": None}, {**STORY, "ai_summary": {"text": "  ", "provider": "local"}}):
        preview = NewsItem(**news_reader.to_legacy_item(story)).model_dump()["aiPreview"]
        assert preview["model"] == "NOT_RUN" and preview["status"] == "NOT_SUMMARISED_YET"
        assert preview["summary"] is None and preview["provider"] is None


def test_t2227_a_summary_is_shown_only_after_the_trade_words_guard():
    """T-2227 (live 29 Oct: 'Traders might buy if the stock stays above Rs 2,020' on the News page): an unchecked summary
    (AIAD without the guard: no ``withheld`` field) is not shown; a withheld one says so; a checked one is shown."""
    said = {"text": "Traders might buy if the stock stays above Rs 2,020.", "provider": "local", "model": "qwen3:8b",
            "created_at": "2026-10-29T07:00:00+00:00"}
    unchecked = NewsItem(**news_reader.to_legacy_item({**STORY, "ai_summary": said})).model_dump()["aiPreview"]
    assert unchecked["summary"] is None and unchecked["status"] == "NOT_SUMMARISED_YET"
    assert all("Traders might buy" not in t for t in unchecked["keyTakeaways"])
    withheld = NewsItem(**news_reader.to_legacy_item({**STORY, "ai_summary": {**said, "withheld": True}})).model_dump()
    assert withheld["aiPreview"]["status"] == "WITHHELD"
    assert withheld["aiPreview"]["summary"] == "Summary withheld: it used trade words."
    assert all("Traders might buy" not in t for t in withheld["aiPreview"]["keyTakeaways"])

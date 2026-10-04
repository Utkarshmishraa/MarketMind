import sys
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[3]
AI_APP_ROOT = Path(__file__).resolve().parents[1]
for candidate in (REPO_ROOT, AI_APP_ROOT):
    if str(candidate) not in sys.path:
        sys.path.insert(0, str(candidate))


from src.services.news_consolidation_service import NewsConsolidationService  # noqa: E402


def test_consolidated_cards_skip_generic_unmapped_macro_stories(monkeypatch):
    from src.services import news_consolidation_service

    monkeypatch.setattr(
        news_consolidation_service,
        "list_news",
        lambda **_kwargs: {
            "items": [
                {
                    "id": "n-1",
                    "title": "India manufacturing growth slows as PMI eases",
                    "description": "Factory demand softens after June reading.",
                    "source": "Source A",
                    "publishedAt": "2026-07-01T00:00:00+00:00",
                    "signal": "BUY",
                    "confidence": 0.75,
                    "tickers": [],
                    "region": "IN",
                    "marketCapBucket": "LARGE",
                    "macroFactors": ["growth-surprise", "rate-cycle"],
                    "verification": {"sources": ["A"], "sourceCount": 1},
                    "rankScore": 78.0,
                    "whyThisCall": "Story one",
                    "aiPreview": {"model": "athena-local-lite", "runId": "r1", "keyTakeaways": ["k1"]},
                },
                {
                    "id": "n-2",
                    "title": "PMI eases as India's manufacturing growth slows",
                    "description": "June reading points to softer momentum.",
                    "source": "Source B",
                    "publishedAt": "2026-07-01T00:00:00+00:00",
                    "signal": "BUY",
                    "confidence": 0.74,
                    "tickers": [],
                    "region": "IN",
                    "marketCapBucket": "LARGE",
                    "macroFactors": ["growth-surprise", "rate-cycle"],
                    "verification": {"sources": ["B"], "sourceCount": 1},
                    "rankScore": 77.0,
                    "whyThisCall": "Story two",
                    "aiPreview": {"model": "athena-local-lite", "runId": "r2", "keyTakeaways": ["k2"]},
                },
            ]
        },
    )
    monkeypatch.setattr(
        news_consolidation_service.AIOrchestrator,
        "handle",
        lambda _intent, payload: payload,
    )

    cards = NewsConsolidationService.consolidated_cards(
        region="IN",
        large_only=True,
        include_us_macro=False,
        min_sources=1,
        ai_model="athena-local-lite",
    )

    assert cards == []


def test_consolidated_cards_use_stable_unique_ids(monkeypatch):
    from src.services import news_consolidation_service

    monkeypatch.setattr(
        news_consolidation_service,
        "list_news",
        lambda **_kwargs: {
            "items": [
                {
                    "id": "n-1",
                    "title": "LT growth story one",
                    "description": "",
                    "source": "Source A",
                    "publishedAt": "2026-07-01T00:00:00+00:00",
                    "signal": "BUY",
                    "confidence": 0.7,
                    "tickers": ["LT"],
                    "region": "IN",
                    "marketCapBucket": "LARGE",
                    "macroFactors": ["capex-cycle"],
                    "verification": {"sources": ["A"], "sourceCount": 1},
                    "rankScore": 72.0,
                    "whyThisCall": "Story one",
                    "aiPreview": {"model": "athena-local-lite", "runId": "r1", "keyTakeaways": ["k1"]},
                },
                {
                    "id": "n-2",
                    "title": "LT growth story two",
                    "description": "",
                    "source": "Source B",
                    "publishedAt": "2026-07-01T00:01:00+00:00",
                    "signal": "BUY",
                    "confidence": 0.71,
                    "tickers": ["LT"],
                    "region": "IN",
                    "marketCapBucket": "LARGE",
                    "macroFactors": ["capex-cycle"],
                    "verification": {"sources": ["B"], "sourceCount": 1},
                    "rankScore": 71.0,
                    "whyThisCall": "Story two",
                    "aiPreview": {"model": "athena-local-lite", "runId": "r2", "keyTakeaways": ["k2"]},
                },
            ]
        },
    )
    monkeypatch.setattr(
        news_consolidation_service.AIOrchestrator,
        "handle",
        lambda _intent, payload: payload,
    )

    cards = news_consolidation_service.NewsConsolidationService.consolidated_cards(
        region="IN",
        large_only=True,
        include_us_macro=False,
        min_sources=1,
        ai_model="athena-local-lite",
    )

    assert len(cards) == 1
    assert cards[0]["id"].startswith("consolidated-")


def test_consolidated_cards_tolerate_null_confidence_and_rank(monkeypatch):
    """One stored story with confidence/rankScore = null used to 500 the whole feed (4 Oct)."""
    from src.services import news_consolidation_service

    story = {
        "id": "n-null",
        "title": "LT wins large order",
        "description": "",
        "source": "Source A",
        "publishedAt": "2026-10-04T00:00:00+00:00",
        "signal": "BUY",
        "confidence": None,
        "tickers": ["LT"],
        "region": "IN",
        "marketCapBucket": "LARGE",
        "macroFactors": [],
        "verification": {"sources": ["A"], "sourceCount": 1},
        "rankScore": None,
        "whyThisCall": "Order win",
    }
    monkeypatch.setattr(news_consolidation_service, "list_news", lambda **_kwargs: {"items": [story]})
    monkeypatch.setattr(news_consolidation_service.AIOrchestrator, "handle", lambda _intent, payload: payload)

    cards = NewsConsolidationService.consolidated_cards(
        region="IN", large_only=True, include_us_macro=False, min_sources=1, ai_model="athena-local-lite"
    )

    assert cards and all(card["confidence"] == 0.5 for card in cards)


def test_num_rejects_non_finite_values():
    """Codex review of T-139: float() accepts "NaN"/"Infinity", which then fail JSON serialisation."""
    from src.services.news_consolidation_service import _num

    assert [_num(v, 0.5) for v in ("NaN", "Infinity", "-inf", float("nan"), None, "x", "0.7")] == [0.5] * 6 + [0.7]

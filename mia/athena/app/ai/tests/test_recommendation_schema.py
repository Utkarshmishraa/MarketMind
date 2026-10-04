import sys
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[3]
AI_APP_ROOT = Path(__file__).resolve().parents[1]
for candidate in (REPO_ROOT, AI_APP_ROOT):
    if str(candidate) not in sys.path:
        sys.path.insert(0, str(candidate))


from src.schemas import Recommendation  # noqa: E402
from src.services import market_feed  # noqa: E402


def test_recommendation_schema_gate_accepts_valid_payload():
    payload = {
        "priority": "high",
        "reason": "Source agreement is strong.",
        "confidence": 0.84,
        "risk": "low",
        "financial_impact": "Signal=BUY, rank=93.2",
        "suggested_action": "Review and place staged order.",
        "deadline": "Before next refresh cycle",
    }

    model = Recommendation(**payload)
    assert model.priority == "high"
    assert model.confidence == 0.84


def test_recommendation_schema_gate_requires_all_fields():
    invalid = {
        "priority": "low",
        "reason": "Missing required fields should fail.",
        "confidence": 0.4,
    }

    failed = False
    try:
        Recommendation(**invalid)
    except Exception:
        failed = True

    assert failed is True


def test_news_detail_payload_includes_standard_recommendation_object():
    item_id = "raw-test-001"
    sample_item = {
        "id": item_id,
        "title": "Sample",
        "description": "Sample description",
        "signal": "BUY",
        "confidence": 0.82,
        "rankScore": 91.2,
        "whyThisCall": "Buy idea because confidence is strong.",
        "verification": {"sourceCount": 2, "clusterSize": 1, "sources": ["A", "B"]},
        "aiPreview": {"keyTakeaways": ["k1", "k2"]},
    }

    old_items_by_id = market_feed._state.get("items_by_id", {})
    old_items = market_feed._state.get("items", [])
    old_fetched = market_feed._state.get("fetched_at")

    market_feed._state["items_by_id"] = {item_id: sample_item}
    market_feed._state["items"] = [sample_item]
    market_feed._state["fetched_at"] = 9999999999

    try:
        detail = market_feed.get_news_item(item_id=item_id, ai_model="athena-local-lite", force=False)
        assert detail is not None
        recommendation = detail.get("recommendation", {})
        Recommendation(**recommendation)
    finally:
        market_feed._state["items_by_id"] = old_items_by_id
        market_feed._state["items"] = old_items
        market_feed._state["fetched_at"] = old_fetched

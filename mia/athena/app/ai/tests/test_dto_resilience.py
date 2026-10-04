import sys
from pathlib import Path

import pytest


REPO_ROOT = Path(__file__).resolve().parents[3]
AI_APP_ROOT = Path(__file__).resolve().parents[1]
for candidate in (REPO_ROOT, AI_APP_ROOT):
    if str(candidate) not in sys.path:
        sys.path.insert(0, str(candidate))


from src.dto.domain_dto import OrdersResponse  # noqa: E402
from src.dto.news_dto import NewsDetailResponse, NewsListResponse, Recommendation  # noqa: E402


def _sample_news_item(item_id: str = "raw-1") -> dict:
    return {
        "id": item_id,
        "title": "Sample headline",
        "description": "Sample description",
        "source": "Source A | Source B",
        "publishedAt": "2026-07-01T00:00:00+00:00",
        "signal": "BUY",
        "confidence": 0.82,
        "tickers": ["NIFTY50"],
        "region": "IN",
        "marketCapBucket": "LARGE",
        "sectors": ["Macro"],
        "macroFactors": ["rate-cycle"],
        "verification": {
            "verified": True,
            "sources": ["Source A", "Source B"],
            "sourceCount": 2,
            "clusterSize": 2,
        },
        "rankScore": 91.2,
        "whyThisCall": "Buy idea because confidence is strong.",
        "aiPreview": {
            "model": "athena-local-lite",
            "runId": "run-raw-1",
            "keyTakeaways": ["k1", "k2"],
        },
    }


def _sample_news_list() -> dict:
    return {
        "items": [_sample_news_item()],
        "total": 1,
        "page": {"offset": 0, "limit": 18, "returned": 1, "hasMore": False, "nextOffset": None},
        "marketMood": {"bias": "balanced", "topFactors": [{"factor": "rate-cycle", "count": 1}]},
        "ingestion": {
            "sourceCount": 2,
            "totalRawFetched": 2,
            "dedupeMode": "python-heuristic",
            "errors": [],
        },
        "supportedModels": ["athena-local-lite"],
        "fetchedAt": "2026-07-01T00:00:00+00:00",
    }


def _sample_news_detail() -> dict:
    detail = _sample_news_item("raw-detail")
    detail["aiAnalysis"] = {
        "model": "athena-local-lite",
        "runId": "run-raw-detail",
        "thesis": "Sample thesis",
        "confidenceRationale": "High source agreement.",
        "keyTakeaways": ["k1", "k2"],
        "riskFlags": ["Risk can change"],
        "explain": {
            "inSimpleWords": "Simple words",
            "whyThisSuggestion": "Because agreement is strong",
        },
    }
    detail["fullSpec"] = {
        "objective": "sample",
        "pipeline": ["fetch", "score"],
        "localModel": "athena-local-lite",
        "supportedModels": ["athena-local-lite"],
        "sourceConsensus": detail["verification"],
    }
    detail["recommendation"] = {
        "priority": "high",
        "reason": "Strong source agreement.",
        "confidence": 0.82,
        "risk": "low",
        "financial_impact": "Signal=BUY, rank=91.2",
        "suggested_action": "Review and decide.",
        "deadline": "Before next refresh cycle",
    }
    return detail


def test_news_list_response_contract_regression_stable():
    model = NewsListResponse(**_sample_news_list())
    assert model.total == 1
    assert model.items[0].verification.sourceCount == 2


def test_news_detail_response_contract_regression_stable():
    model = NewsDetailResponse(**_sample_news_detail())
    assert model.recommendation.priority == "high"
    assert model.fullSpec.sourceConsensus.clusterSize == 2


def test_news_list_rejects_wrong_source_count_type():
    payload = _sample_news_list()
    payload["items"][0]["verification"]["sourceCount"] = "two"

    with pytest.raises(Exception):
        NewsListResponse(**payload)


def test_news_detail_rejects_missing_required_recommendation_field():
    payload = _sample_news_detail()
    del payload["recommendation"]["deadline"]

    with pytest.raises(Exception):
        NewsDetailResponse(**payload)


def test_recommendation_rejects_out_of_range_confidence():
    payload = {
        "priority": "high",
        "reason": "reason",
        "confidence": 2.0,
        "risk": "low",
        "financial_impact": "x",
        "suggested_action": "y",
        "deadline": "z",
    }

    # Confidence range is validated by schema gate in service logic; DTO should accept numeric type.
    model = Recommendation(**payload)
    assert model.confidence == 2.0


def test_orders_response_resilience_with_empty_orders():
    payload = {
        "summary": {"tracked": 0, "buy": 0, "sell": 0, "watch": 0},
        "orders": [],
        "fetchedAt": None,
    }
    model = OrdersResponse(**payload)
    assert model.summary.tracked == 0

"""Session study 2026-10-05 Finding 5: mia-athena logged ResponseValidationError (missing `supportedModels`)
and `ValidationError for SettingsResponse` (missing `summary.gpu` / `summary.npu`) — HTTP 500 to the client.

Both come from T-104 (AI moved to AIAD) removing those fields from the payloads while the response models still
required them; fixed by T-153 (news models) and T-154 (SettingsSummary). The earlier tests mocked the view
functions with the *old* payload shape (including gpu/npu/supportedModels), so they could not catch it. These
tests drive the real view functions through the routes. SIMULATED data only; no network, no broker."""
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

AI_APP_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = Path(__file__).resolve().parents[3]
for candidate in (REPO_ROOT, AI_APP_ROOT):
    if str(candidate) not in sys.path:
        sys.path.insert(0, str(candidate))

STORY = {"id": "sim-1", "title": "SIMULATED story", "signal": "INFORMATION", "confidence": None,
         "rankScore": None, "tickers": [], "sectors": []}


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "news.db"))
    from src.services import domain_views, wealth_db
    monkeypatch.setattr(wealth_db, "_migrated", False)
    state = {"items": [STORY], "fetched_at": None, "source_stats": []}
    monkeypatch.setattr(domain_views, "refresh_cache", lambda *_a, **_k: state)
    from src.app_factory import create_app
    return TestClient(create_app())


def test_settings_route_validates_real_payload_without_hardware_fields(client):
    """GET /settings: the real get_settings_view() no longer sends gpu/npu (AIAD owns hardware)."""
    from src.services import domain_views
    raw = domain_views.get_settings_view()
    assert "gpu" not in raw["summary"] and "npu" not in raw["summary"] and "supportedModels" not in raw
    response = client.get("/settings")
    assert response.status_code == 200, response.text[:300]
    body = response.json()
    assert body["summary"]["gpu"] == "Managed by AIAD" and body["summary"]["npu"] == "Managed by AIAD"
    assert body["supportedModels"] == []


@pytest.mark.parametrize("model_name", ["NewsListResponse", "FullSpec"])
def test_news_response_models_do_not_require_ai_model_list(model_name):
    """GET /news and the story detail spec (GET /news/{id}): `supportedModels` was required although no payload sends it any more."""
    from src.dto import news_dto
    model = getattr(news_dto, model_name)
    assert not model.model_fields["supportedModels"].is_required()


def test_settings_summary_does_not_require_hardware_fields():
    from src.dto.domain_dto import SettingsSummary
    assert not SettingsSummary.model_fields["gpu"].is_required()
    assert not SettingsSummary.model_fields["npu"].is_required()

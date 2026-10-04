import sys
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[3]
AI_APP_ROOT = Path(__file__).resolve().parents[1]
for candidate in (REPO_ROOT, AI_APP_ROOT):
    if str(candidate) not in sys.path:
        sys.path.insert(0, str(candidate))


from src.services import ai_runtime_manager  # noqa: E402


def test_runtime_manager_resolves_profiles_to_high_value_local_models(monkeypatch):
    monkeypatch.setattr(
        ai_runtime_manager.hardware,
        "detect_gpu",
        lambda: {
            "available": True,
            "backend": "cuda",
            "details": {"gpu": "RTX 5070 Ti", "memory": "16376 MiB", "driver": "0"},
        },
    )
    monkeypatch.setattr(
        ai_runtime_manager,
        "list_installed_models",
        lambda: ("llama3.1:8b-instruct-q8_0", "qwen3:8b", "deepseek-r1:14b"),
    )

    report = ai_runtime_manager.runtime_report()

    assert report["recommendedProfile"] == "maximum_accuracy"
    assert report["recommendations"]["news_summary"] == "qwen3:8b"
    assert report["recommendations"]["balanced"] == "qwen3:8b"
    assert report["recommendations"]["portfolio_analysis"] == "qwen3:8b"


def test_legacy_model_aliases_map_to_profiles():
    assert ai_runtime_manager.resolve_model("athena-local-lite", task="news_summary", installed_models=()) == "qwen3:8b"
    assert ai_runtime_manager.resolve_model("athena-local-balanced", task="news_consolidate", installed_models=()) == "qwen3:8b"
    assert ai_runtime_manager.resolve_model("athena-local-deep", task="portfolio_analysis", installed_models=()) == "qwen3:8b"


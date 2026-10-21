from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
DOC_PATH = ROOT / "docs/architecture/MODULAR-ARCHITECTURE.md"


def test_modular_architecture_documents_layers_and_existing_boundaries():
    document = DOC_PATH.read_text(encoding="utf-8")

    required_sections = (
        "## Current structure",
        "## Responsibility rules",
        "## Target folder conventions",
        "## Service and dependency boundaries",
        "## Migration sequence",
        "## Required checks for each extraction",
    )
    for section in required_sections:
        assert section in document

    representative_paths = (
        "mia/web/app/system/page.jsx",
        "mia/web/app/api/broker/kite/credentials/route.js",
        "mia/web/lib/api-client.js",
        "mia/server/src/controllers/",
        "mia/server/src/dto/",
        "mia/server/src/services/",
        "mia/orchestrator/ideas/",
        "mia/trade_tracker/",
        "mia/signal_engine/",
    )
    for path in representative_paths:
        assert f"`{path}`" in document
        assert (ROOT / path).exists()

    assert "Do not import Python code across service boundaries" in document
    assert "neither API key nor secret is ever returned" in document

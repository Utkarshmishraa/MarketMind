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
        "core/web/app/system/page.jsx",
        "core/web/app/api/broker/kite/credentials/route.js",
        "core/web/lib/api-client.js",
        "core/broker/src/controllers/",
        "core/broker/src/dto/",
        "core/broker/src/services/",
        "core/ideas/ideas/",
        "core/trades/",
        "core/collector/",
    )
    for path in representative_paths:
        assert f"`{path}`" in document
        assert (ROOT / path).exists()

    assert "Do not import Python code across service boundaries" in document
    assert "neither API key nor secret is ever returned" in document

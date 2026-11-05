"""R11-38 (T-2732): the docs name files that exist: the Desk-review spec that was deleted is no longer named, the order
margin calculation lives in core/market_data/order_margin.py, and AIAD's knowledge routes in ai/src/aiad/api/."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _doc(name: str) -> str:
    return (ROOT / "docs" / name).read_text(encoding="utf-8")


def test_retired_file_names_are_gone_from_the_docs():
    assert "t1601-react-desk-context-review.spec.ts" not in _doc("COMMANDS.md")
    assert "order_margin_service.py" not in _doc("DECISIONS.md")
    assert "`ai/api/knowledge_routes.py`" not in _doc("ARCHITECTURE.md")


def test_the_named_files_exist():
    assert "`core/market_data/order_margin.py`" in _doc("DECISIONS.md")
    assert "`ai/src/aiad/api/knowledge_routes.py`" in _doc("ARCHITECTURE.md")
    for path in ("core/market_data/order_margin.py", "ai/src/aiad/api/knowledge_routes.py"):
        assert (ROOT / path).is_file(), path

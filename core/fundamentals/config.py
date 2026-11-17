"""The one reader of core/config/fundamentals.yaml (company research): the filing refresh, the stored-news job and the
ideas service's read-only Research > Companies view all read it here (no web client is imported with it)."""
from __future__ import annotations

from pathlib import Path

CONFIG = Path(__file__).resolve().parents[1] / "config" / "fundamentals.yaml"


def load_config(path: Path | str | None = None) -> dict:
    from config_cache import load_yaml
    block = (load_yaml(path or CONFIG) or {}).get("fundamentals")
    if not isinstance(block, dict):
        raise ValueError("config/fundamentals.yaml has no fundamentals block")
    return block

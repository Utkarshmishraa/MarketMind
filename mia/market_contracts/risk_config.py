"""The one reader of config/risk_budget.yaml (its `risk_budget` block), shared by decisions (sizing facts, card checks)
and trades (the stop-near check of a held option). T-2145 moved it here from orchestrator/risk_budget.py so trades no
longer imports decisions code. A missing or unreadable file gives {}: every check that needs it is UNAVAILABLE.
"""
from __future__ import annotations

from pathlib import Path

import yaml

from config_cache import load_yaml

CONFIG_PATH = Path(__file__).resolve().parents[1] / "config" / "risk_budget.yaml"


def load_config(path: Path | None = None) -> dict:
    try:
        data = load_yaml(path or CONFIG_PATH) or {}   # T-1515: parsed once per file content
    except (OSError, yaml.YAMLError):
        return {}
    block = data.get("risk_budget") if isinstance(data, dict) else None
    return block if isinstance(block, dict) else {}

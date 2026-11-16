"""Selection model pipeline (T-184, with T-188 regime and T-014 news features) — SHADOW research only.

Builds as-of features for replay/live ideas, labels them with the shared outcome labeller, fits an
interpretable calibrated model of P(T1 before stop) and expected value after costs, validates it
walk-forward on development sessions and evaluates the untouched holdout once. Output is a report and
a ranking file; nothing here changes alerts, approves trades or promotes a model.
"""
from __future__ import annotations

from hashlib import sha256
from pathlib import Path
from typing import Any

import yaml

CORE_ROOT = Path(__file__).resolve().parents[2]
CONFIG_PATH = CORE_ROOT / "config" / "selection.yaml"


def load_config(path: Path | None = None) -> dict[str, Any]:
    raw = Path(path or CONFIG_PATH).read_bytes()
    config = yaml.safe_load(raw) or {}
    config["config_version"] = sha256(raw).hexdigest()[:12]
    return config


def resolve(path: str | Path, base: Path = CORE_ROOT) -> Path:
    candidate = Path(path)
    return candidate if candidate.is_absolute() else base / candidate


def data_root(config: dict) -> Path | None:
    """First configured replay cache root that exists (None when no cache is present)."""
    for root in config["data"]["roots"]:
        path = resolve(root)
        if path.is_dir():
            return path
    return None



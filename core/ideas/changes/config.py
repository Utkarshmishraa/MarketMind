"""The one reader of core/config/changes.yaml (UNCALIBRATED; no number of the feed lives in code)."""
from __future__ import annotations

import os
from pathlib import Path

import yaml

CONFIG_PATH = Path(__file__).resolve().parents[2] / "config" / "changes.yaml"
CONFIG_ENV = "CHANGES_CONFIG"
STATUS = "UNCALIBRATED"
STATUS_REASON = "first pre-registered numbers; no primary source publishes cut-offs for what changed and none is replayed yet"
REQUIRED = ("tiers", "feed", "record", "grading", "detectors")


class ChangesConfigError(ValueError):
    """changes.yaml is missing or lacks a block the feed needs (never a guessed default)."""


def load(path: Path | str | None = None) -> dict:
    target = Path(path or os.environ.get(CONFIG_ENV) or CONFIG_PATH)
    try:
        data = yaml.safe_load(target.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError) as exc:
        raise ChangesConfigError(f"changes config unreadable: {target} ({type(exc).__name__})") from exc
    missing = [k for k in REQUIRED if not isinstance(data.get(k), dict)]
    if missing:
        raise ChangesConfigError(f"changes config lacks {', '.join(missing)}")
    weights = data["tiers"].get("weights") or {}
    cap = data["tiers"].get("magnitude_cap")
    if not all(t in weights for t in ("position", "watch", "market")) or cap is None:
        raise ChangesConfigError("changes config: tiers need weights for position, watch, market and magnitude_cap")
    if float(cap) * float(weights["market"]) >= float(weights["position"]) * 1.0:
        raise ChangesConfigError("changes config: the capped market item would outrank the smallest position item")
    return data

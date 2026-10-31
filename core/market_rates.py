"""Dated market rates (T-377): the single reader of core/config/market_rates.yaml. Standard library plus PyYAML."""
from __future__ import annotations

import math
from pathlib import Path

import yaml

RATES_FILE = Path(__file__).resolve().parent / "config" / "market_rates.yaml"
# Used only when the file is unreadable; equals the file's value on 7 Oct 2026 (RBI 91-day T-bill 5.2089 %, 9 Sep 2026).
FALLBACK_RISK_FREE_RATE = 0.0552


def load(path: Path | str | None = None) -> dict:
    try:
        data = yaml.safe_load(Path(path or RATES_FILE).read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError):
        return {}
    return data if isinstance(data, dict) else {}


def risk_free_rate(path: Path | str | None = None) -> float:
    value = load(path).get("risk_free_rate")
    ok = isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and 0.0 <= value <= 0.2
    return float(value) if ok else FALLBACK_RISK_FREE_RATE

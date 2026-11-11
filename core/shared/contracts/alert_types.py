"""T-905 / SSOT-04: the one retired alert-type list (config/alerts.yaml ``retired.events``), read by the Tracker and
the alert load control. The browser has no copy: core/tests/test_t905_alert_types.js checks that no retired type has a
sound, banner or flash in web/lib/desk-logic/alerts-fx.js. Pure file read; no service imports.
"""
from __future__ import annotations

from pathlib import Path

import yaml

ALERTS_CONFIG = Path(__file__).resolve().parents[2] / "config" / "alerts.yaml"
_CACHE: dict[tuple[str, float], frozenset[str]] = {}


class AlertTypesError(ValueError):
    """config/alerts.yaml has no readable ``retired.events`` list."""


def retired_alert_types(path: Path | None = None) -> frozenset[str]:
    """Upper-cased retired alert types. Raises AlertTypesError when the file or the list cannot be read (callers decide
    their own fail-safe; nothing here guesses a list)."""
    source = Path(path or ALERTS_CONFIG)
    try:
        key = (str(source), source.stat().st_mtime)
        if key in _CACHE:
            return _CACHE[key]
        raw = yaml.safe_load(source.read_text(encoding="utf-8"))
    except (OSError, ValueError, yaml.YAMLError) as exc:
        raise AlertTypesError(f"alerts config unreadable: {exc}") from exc
    block = raw.get("retired") if isinstance(raw, dict) else None
    listed = block.get("events") if isinstance(block, dict) else None
    if not isinstance(listed, list) or not all(isinstance(e, str) and e.strip() for e in listed):
        raise AlertTypesError("alerts.yaml retired.events must be a list of event type names")
    value = frozenset(e.strip().upper() for e in listed)
    _CACHE.clear()
    _CACHE[key] = value
    return value

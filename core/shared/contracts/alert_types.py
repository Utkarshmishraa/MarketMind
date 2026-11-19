"""T-905 / SSOT-04: the one retired alert-type list (config/alerts.yaml ``retired.events``), read by the Tracker and
the alert load control. The browser has no copy: core/tests/test_t905_alert_types.js checks that no retired type has a
sound, banner or flash in web/lib/desk-logic/alerts-fx.js. Pure file read; no service imports.

T-3190: CAPTURE_LOSS, live minutes the collector lost (ideas/alerts/ops_facts.report_capture_in), is its own kind in the
data tier (alerts.yaml ``tiers.data``: ACTION whatever you hold, never a restart); it was a SERVICE_DOWN before.
"""
from __future__ import annotations

from pathlib import Path

import yaml

ALERTS_CONFIG = Path(__file__).resolve().parents[2] / "config" / "alerts.yaml"
_CACHE: dict[tuple[str, float, tuple[str, ...]], frozenset[str]] = {}


CAPTURE_LOSS = "CAPTURE_LOSS"   # T-3190: the one kind of a day's lost live data (was SERVICE_DOWN)
# T-3353: the external backup drive not attached (ideas/alerts/backup_drive.py); data tier, one alert per outage
BACKUP_DRIVE_MISSING = "BACKUP_DRIVE_MISSING"
# T-3738: an official news source (exchange filings, RBI, SEBI, ...) with no good read in session
# (ideas/alerts/news_sources.py); in no alerts.yaml tier, so never a sound; one alert per source and session
NEWS_SOURCE_SILENT = "NEWS_SOURCE_SILENT"
# T-3612: a ready multi-leg setup the Desk proposes (ideas/ideas/strategy_ideas); INFO, never takeable, never an order
STRATEGY_IDEA = "STRATEGY_IDEA"
STRATEGY_PRODUCER = "strategy_ideas"
# T-4259: the alerts about the system, not about an idea or a trade: they live in the alert strip and on System, never in the
# Ideas page's rows or its Take now count (the one list; the browser's strip reads the alert's own payload)
SERVICE_DOWN = "SERVICE_DOWN"   # T-2126: a watchdog incident (a service unhealthy or down, the stream down in session)
SYSTEM_KINDS = frozenset({SERVICE_DOWN, CAPTURE_LOSS, BACKUP_DRIVE_MISSING, NEWS_SOURCE_SILENT})


class AlertTypesError(ValueError):
    """config/alerts.yaml has no readable ``retired.events`` list."""


def _events(path: Path | None, where: tuple[str, ...]) -> frozenset[str]:
    source = Path(path or ALERTS_CONFIG)
    try:
        key = (str(source), source.stat().st_mtime, where)
        if key in _CACHE:
            return _CACHE[key]
        raw = yaml.safe_load(source.read_text(encoding="utf-8"))
    except (OSError, ValueError, yaml.YAMLError) as exc:
        raise AlertTypesError(f"alerts config unreadable: {exc}") from exc
    block = raw
    for name in where:
        block = block.get(name) if isinstance(block, dict) else None
    listed = block.get("events") if isinstance(block, dict) else None
    if not isinstance(listed, list) or not all(isinstance(e, str) and e.strip() for e in listed):
        raise AlertTypesError(f"alerts.yaml {'.'.join(where)}.events must be a list of event type names")
    value = frozenset(e.strip().upper() for e in listed)
    for stale in [k for k in _CACHE if k[2] == where]:
        del _CACHE[stale]
    _CACHE[key] = value
    return value


def retired_alert_types(path: Path | None = None) -> frozenset[str]:
    """Upper-cased retired alert types. Raises AlertTypesError when the file or the list cannot be read (callers decide
    their own fail-safe; nothing here guesses a list)."""
    return _events(path, ("retired",))


def data_alert_types(path: Path | None = None) -> frozenset[str]:
    """T-3190: upper-cased data-tier alert types (alerts.yaml ``tiers.data``: the machine lost data; ACTION whatever you
    hold, never a restart). Raises AlertTypesError like retired_alert_types."""
    return _events(path, ("tiers", "data"))

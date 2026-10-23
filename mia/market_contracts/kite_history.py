"""Kite historical candles: the most calendar days asked in ONE request, by interval (T-1548, 24 Oct 2026).

The one place of this cap is mia/config/kite_limits.yaml ``history_max_days``; this module is its one reader, shared by
the server's live-chart pager (chart_history_service) and replay_lab/tools/fetch_history.py. The other fetchers keep
smaller chunk sizes of their own, checked against it (orchestrator/tests/test_t1548_kite_history_cap.py).
UNVALIDATED: Kite publishes no per-request cap (https://kite.trade/docs/connect/v3/historical/, retrieved 2026-10-24);
the values come from Kite's error text as reported on the Kite forum (secondary), see the yaml. No network, no Kite
call, no service imports.
"""
from __future__ import annotations

from pathlib import Path

LIMITS_FILE = Path(__file__).resolve().parents[1] / "config" / "kite_limits.yaml"
HISTORY_INTERVALS = ("minute", "3minute", "5minute", "10minute", "15minute", "30minute", "60minute", "day")


def load_history_max_days(path: Path = LIMITS_FILE) -> dict[str, int]:
    """interval -> days. Every Kite interval needs a positive whole number; a missing or malformed block is an error,
    never a guess."""
    import yaml
    days = (yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}).get("history_max_days") or {}
    if set(days) != set(HISTORY_INTERVALS) or any(type(v) is not int or v <= 0 for v in days.values()):
        raise ValueError(f"{path}: history_max_days needs a positive whole number for each of {HISTORY_INTERVALS}")
    return {name: days[name] for name in HISTORY_INTERVALS}


HISTORY_MAX_DAYS: dict[str, int] = load_history_max_days()

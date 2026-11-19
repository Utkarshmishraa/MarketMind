"""The one reader of core/config/mood.yaml (UNCALIBRATED; no number of the mood lives in code)."""
from __future__ import annotations

import os
from datetime import date, datetime, time
from pathlib import Path
from typing import Any

import yaml

import shared.session

CONFIG_PATH = Path(__file__).resolve().parents[2] / "config" / "mood.yaml"
CONFIG_ENV = "MOOD_CONFIG"
STATUS = "UNCALIBRATED"
STATUS_REASON = "first pre-registered thresholds; no primary source publishes mood cut-offs and none is replayed yet"


class MoodConfigError(ValueError):
    """mood.yaml is missing or lacks a block the mood needs (never a guessed default)."""


REQUIRED = ("weights", "label", "positioning", "breadth", "volatility", "cues", "news", "sentiment", "price", "record",
            "freshness", "serve")


def load(path: Path | str | None = None) -> dict:
    target = Path(path or os.environ.get(CONFIG_ENV) or CONFIG_PATH)
    try:
        data = yaml.safe_load(target.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError) as exc:
        raise MoodConfigError(f"mood config unreadable: {target} ({type(exc).__name__})") from exc
    missing = [k for k in REQUIRED if not isinstance(data.get(k), dict)]
    if missing:
        raise MoodConfigError(f"mood config lacks {', '.join(missing)}")
    return data


def read_points(cfg: dict, day: date, schedule=None) -> list[tuple[str, datetime]]:
    """[(point label 'HH:MM', IST instant)] of the day's fixed read times, resolved in the day's era (shared.session);
    [] when the schedule cannot say (fails closed: no read is stored on an unverified day)."""
    sched = schedule or shared.session.load()
    out = []
    for value in cfg["record"]["read_points"]:
        try:
            t = shared.session.resolve_time(value, day, sched)
        except Exception:  # noqa: BLE001 - an unreadable anchor is no read point, never a guessed time
            t = None
        if isinstance(t, time):
            at = sched.at(day, t)
            if at is not None:
                out.append((f"{t:%H:%M}", at))
    return sorted(out, key=lambda p: p[1])


def anchor_at(value: Any, day: date, schedule=None) -> datetime | None:
    sched = schedule or shared.session.load()
    try:
        t = shared.session.resolve_time(value, day, sched)
    except Exception:  # noqa: BLE001
        return None
    return sched.at(day, t) if isinstance(t, time) else None

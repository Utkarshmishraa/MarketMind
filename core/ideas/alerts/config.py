"""T-911: the ``service`` block of config/alerts.yaml (TTL per tier / kind, cooldown per kind, supersede pairs, the Desk
check thresholds). Presentation and bookkeeping only.

An invalid block never hides an alert (alerts.yaml rule): ``load()`` then returns SAFE values (no cooldown, so every
repeat may fire; the critical TTL for every tier) with ``error`` set, and the service logs it.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

ALERTS_CONFIG = Path(__file__).resolve().parents[2] / "config" / "alerts.yaml"
TIERS = ("critical", "action", "info")
SESSION_END = "session_end"
SAFE_TTL_SECONDS = 259200.0
SAFE_APPROACH = {"stop_fraction": 0.25, "target_fraction": 0.15, "min_denominator_pct": 0.03}
SAFE_OVERDUE_MINUTES = 10.0   # T-1040: the UX table's "passed 10 min ago" (alerts.yaml service.plan_exit_overdue_minutes)


class AlertServiceConfigError(ValueError):
    """The ``service`` block is missing or invalid."""


def _ttl(value: Any, name: str) -> float | str:
    if value == SESSION_END:
        return SESSION_END
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
        raise AlertServiceConfigError(f"{name} must be a positive number of seconds or '{SESSION_END}'")
    return float(value)


def _seconds(value: Any, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0:
        raise AlertServiceConfigError(f"{name} must be a number of seconds >= 0")
    return float(value)


def _fraction(value: Any, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 < value <= 1:
        raise AlertServiceConfigError(f"{name} must be a fraction in (0, 1]")
    return float(value)


def clear_margin(raw: dict) -> float:
    """T-1248: alerts.yaml ``approach_hysteresis.clear_margin`` (UNCALIBRATED, ADVISORY): how far past its approach
    fraction an OPEN approaching alert must move before it clears. Missing or invalid = 0 (one line: clears sooner, so
    a bad value never keeps an alert open or hides one)."""
    block = raw.get("approach_hysteresis") if isinstance(raw, dict) else None
    value = block.get("clear_margin") if isinstance(block, dict) else None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value < 1:
        return 0.0
    return float(value)


def liquidity_margin(raw: dict) -> float:
    """T-1335: alerts.yaml ``liquidity_hysteresis.clear_margin`` (UNCALIBRATED, ADVISORY): the share of each
    option_quality limit an open LIQUIDITY_WORSENED alert's contract must beat on a fresh read before it clears
    (spread <= max * (1 - m), volume and OI >= min * (1 + m)). Missing or invalid = 0 (clears at the limit itself)."""
    block = raw.get("liquidity_hysteresis") if isinstance(raw, dict) else None
    value = block.get("clear_margin") if isinstance(block, dict) else None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value < 1:
        return 0.0
    return float(value)


def liquidity_hard_factor(raw: dict) -> float:
    """T-3201: alerts.yaml ``liquidity_hysteresis.hard_spread_factor`` (UNCALIBRATED, ADVISORY): a held leg is hard to exit when its fresh spread is past this many times the option_quality limit, or it has no bid.
    Missing or invalid = 1 (any spread past the limit sounds: a config error never hides an alert)."""
    block = raw.get("liquidity_hysteresis") if isinstance(raw, dict) else None
    value = block.get("hard_spread_factor") if isinstance(block, dict) else None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 1:
        return 1.0
    return float(value)


def liquidity_refire_step(raw: dict) -> float:
    """T-2002: alerts.yaml ``liquidity_hysteresis.refire_step`` (UNCALIBRATED, ADVISORY): a position leg whose thin
    read the user was already told (an earlier firing that cleared, or the thin quote its idea was shown with) re-opens
    LIQUIDITY_WORSENED only when the spread rose by this share of that read (or the bid vanished, or another limit is
    past). Missing or invalid = 0 (any thin read re-opens it: a config error never hides an alert)."""
    block = raw.get("liquidity_hysteresis") if isinstance(raw, dict) else None
    value = block.get("refire_step") if isinstance(block, dict) else None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value <= 10:
        return 0.0
    return float(value)


def close_absent_grace(raw: dict) -> float | None:
    """T-2037: alerts.yaml ``alert_clear.absent_grace_seconds`` (UNCALIBRATED, ADVISORY): an open alert of a position the
    Tracker's positions read no longer holds is resolved (POSITION_CLOSED) once it fired at least this long ago, so an
    alert of a position opened after that read is never cleared by it. Missing or invalid = None: only the Tracker's
    own close event clears (a config error never hides an alert)."""
    block = raw.get("alert_clear") if isinstance(raw, dict) else None
    value = block.get("absent_grace_seconds") if isinstance(block, dict) else None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 < value <= 3600:
        return None
    return float(value)


def parse(raw: dict) -> dict:
    """Validate the ``service`` block. Raises AlertServiceConfigError."""
    block = raw.get("service") if isinstance(raw, dict) else None
    if not isinstance(block, dict):
        raise AlertServiceConfigError("alerts.yaml has no service block (T-911)")
    try:
        ttl = {t: _ttl(block["ttl_seconds"][t], f"service.ttl_seconds.{t}") for t in TIERS}
        by_kind = {str(k).upper(): _ttl(v, f"service.ttl_by_kind.{k}") for k, v in (block.get("ttl_by_kind") or {}).items()}
        cool = block["cooldown_seconds"]
        cooldown = {"default": _seconds(cool["default"], "service.cooldown_seconds.default"),
                    "by_kind": {str(k).upper(): _seconds(v, f"service.cooldown_seconds.by_kind.{k}")
                                for k, v in (cool.get("by_kind") or {}).items()}}
        supersedes = {str(k).upper(): tuple(str(x).upper() for x in v) for k, v in (block.get("supersedes") or {}).items()}
        approach = (block.get("derived") or {})["approach"]
        approach = {k: _fraction(approach[k], f"service.derived.approach.{k}") for k in SAFE_APPROACH}
        approach["clear_margin"] = clear_margin(raw)
        overdue = block.get("plan_exit_overdue_minutes", SAFE_OVERDUE_MINUTES)
        if isinstance(overdue, bool) or not isinstance(overdue, (int, float)) or overdue <= 0:
            raise AlertServiceConfigError("service.plan_exit_overdue_minutes must be a positive number of minutes")
        overdue = float(overdue)
    except (KeyError, TypeError, AttributeError) as exc:
        raise AlertServiceConfigError(f"service block incomplete or invalid: {exc!r}") from exc
    if ttl["critical"] == SESSION_END:
        # a stop / exit on a held position must survive the session close until it is acknowledged or its TTL passes
        raise AlertServiceConfigError("service.ttl_seconds.critical must be seconds, not session_end")
    for kind, lower in supersedes.items():
        if kind in lower:
            raise AlertServiceConfigError(f"service.supersedes.{kind} lists itself")
    return {"ttl": ttl, "ttl_by_kind": by_kind, "cooldown": cooldown, "supersedes": supersedes,
            "approach": approach, "liquidity": {"clear_margin": liquidity_margin(raw),
                                                "refire_step": liquidity_refire_step(raw), "hard_spread_factor": liquidity_hard_factor(raw)}, "overdue_minutes": overdue,
            "close_absent_grace_s": close_absent_grace(raw), "error": None}


def safe(error: str) -> dict:
    """The values used when the block is invalid: nothing is suppressed, nothing expires before the critical TTL."""
    return {"ttl": {t: SAFE_TTL_SECONDS for t in TIERS}, "ttl_by_kind": {},
            "cooldown": {"default": 0.0, "by_kind": {}}, "supersedes": {}, "approach": {**SAFE_APPROACH, "clear_margin": 0.0},
            "liquidity": {"clear_margin": 0.0, "refire_step": 0.0, "hard_spread_factor": 1.0}, "overdue_minutes": SAFE_OVERDUE_MINUTES,
            "close_absent_grace_s": None, "error": error}


def load(path: Path | None = None) -> dict:
    """The validated block, or ``safe(...)`` with the reason when it cannot be read (never raises)."""
    try:
        from config_cache import load_yaml   # T-1515: parsed once per file content (an edit applies on the next read)
        raw = load_yaml(path or ALERTS_CONFIG) or {}
        return parse(raw)
    except AlertServiceConfigError as exc:
        return safe(str(exc))
    except Exception as exc:  # noqa: BLE001 - unreadable file: fail toward visibility, never hide an alert
        return safe(f"alerts.yaml unreadable: {type(exc).__name__}")


def cooldown_for(kind: str, cfg: dict) -> float:
    return cfg["cooldown"]["by_kind"].get(kind, cfg["cooldown"]["default"])


def ttl_for(kind: str, severity: str, cfg: dict) -> float | str:
    return cfg["ttl_by_kind"].get(kind, cfg["ttl"].get(severity, cfg["ttl"]["info"]))

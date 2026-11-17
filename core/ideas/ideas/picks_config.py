"""Today's picks: the board's settings (config/picks.yaml resolved against risk.yaml and ideas.yaml) and the day's
schedule times they name (T-873: an 'HH:MM' literal or a session-schedule anchor). Split out of picks.py (17 Nov 2026,
one role per module)."""
from __future__ import annotations

from datetime import time as dtime
from pathlib import Path
from typing import Any

import yaml

from config_cache import load_yaml
from shared.session import IST
from ideas import clock as clk
from ideas import reward_risk
from shared.contracts.numeric import finite_number
from shared.contracts.risk_rules import RISK_CONFIG   # T-2144: one path of risk.yaml
from ideas.ideas.picks_scoring import COMPONENTS


CONFIG_DIR = Path(__file__).resolve().parents[2] / "config"
PICKS_CONFIG = CONFIG_DIR / "picks.yaml"
IDEAS_CONFIG = CONFIG_DIR / "ideas.yaml"


# --------------------------------------------------------------------------------------------- configuration
class PicksConfigError(ValueError):
    pass


def _hhmm(value: Any, name: str) -> dtime:
    try:
        return dtime.fromisoformat(str(value))
    except ValueError as exc:
        raise PicksConfigError(f"{name}: not HH:MM ({value!r})") from exc


def _schedule_time(value: Any, name: str, day) -> dtime:
    """T-873: 'HH:MM' (a labelled policy literal) or a session-schedule anchor ('CM_CAS.close'), resolved for ``day``."""
    import shared.session
    try:
        resolved = shared.session.resolve_time(value, day)
    except Exception as exc:  # noqa: BLE001 - a bad value is a config error
        raise PicksConfigError(f"{name}: not HH:MM or a schedule anchor ({value!r})") from exc
    if resolved is None:
        raise PicksConfigError(f"{name}: the session schedule has no {value!r} for {day}")
    return resolved


def session_end_on(cfg: dict, day) -> dtime:
    """T-873: when picks stop tracking on ``day`` (the anchor resolved in that day's schedule era)."""
    spec = cfg.get("session_end_spec")
    if spec is None:
        return cfg["session_end"]
    try:
        return _schedule_time(spec, "session_end_ist", day)
    except PicksConfigError:
        return cfg["session_end"]


def session_open_on(day) -> dtime | None:
    """T-873: the continuous-session open from the schedule (was a 09:15 literal); None when the schedule is unreadable."""
    import shared.session
    try:
        return shared.session.resolve_time("CM_CAS.open", day)
    except Exception:  # noqa: BLE001 - unreadable schedule: no session (fail closed)
        return None


def load_config(picks_path: Path | None = None, risk_path: Path | None = None,
                ideas_path: Path | None = None) -> dict:
    """picks.yaml resolved against risk.yaml (min R:R, last entry) and ideas.yaml (entry buffer, max gap, flash stop ATR).
    Raises PicksConfigError when anything needed is missing: the board then reports the reason and shows nothing."""
    try:
        raw = load_yaml(picks_path or PICKS_CONFIG) or {}   # T-1515: each parsed once per file content
        risk = load_yaml(risk_path or RISK_CONFIG) or {}
        ideas = load_yaml(ideas_path or IDEAS_CONFIG) or {}
        board, tracking, selection = raw["board"], raw["tracking"], raw["selection"]
        entry = risk.get("entry") or {}
        equity = ideas["equity"]
        cfg = {
            "max_picks": int(board["max_picks"]), "max_triggered": int(board["max_triggered_per_day"]),
            "more_max": int(board["more_max"]),
            "rescore": sorted(_hhmm(t, "rescore_times_ist") for t in board["rescore_times_ist"]),
            "replace_margin": float(board["replace_margin"]), "evaluate_seconds": max(1.0, float(board["evaluate_seconds"])),
            "near_atr": float(tracking["near_atr"]), "near_exit_factor": float(tracking["near_exit_factor"]),
            "confirm_on_close": bool(tracking["confirm_on_close"]),
            "last_entry": _schedule_time(tracking.get("last_entry_ist") or entry.get("last_new_entry_time_ist"), "last_entry",
                                         clk.now(IST).date()),   # T-874: may be a schedule anchor
            "session_end": _schedule_time(tracking["session_end_ist"], "session_end_ist", clk.now(IST).date()),
            "session_end_spec": tracking["session_end_ist"],   # T-873: resolved per day by session_end_on
            "max_tick_age": float(tracking["max_tick_age_seconds"]),
            "engine_timeout": float(tracking["engine_timeout_seconds"]),
            "lookups_max": int(tracking["indicator_lookups_max"]),
            "min_rr": finite_number(selection.get("min_rr")) if selection.get("min_rr") is not None else finite_number(entry.get("min_risk_reward")),
            "enforce_min_rr": bool(selection["enforce_min_rr"]),
            "weights": {k: float(selection["weights"][k]) for k in COMPONENTS},
            "comp": dict(selection["components"]), "index_symbols": list(selection["index_symbols"]),
            "buffer_pct": float(equity["entry_buffer_pct"]), "max_gap_atr": float(equity["max_gap_atr"]),
            "flash_stop_atr": float(equity["flash"]["stop_atr"]), "lookback": int(equity["breakout"]["lookback_sessions"]),
            "algorithm_version": raw.get("algorithm_version"),
            "gate_mode": (risk.get("backtest_gate") or {}).get("mode"),
            "rr_basis": reward_risk.basis_of(entry),   # T-1522: the gate's basis, judged against the same minimum
        }
    except (OSError, yaml.YAMLError, KeyError, TypeError, ValueError) as exc:
        raise PicksConfigError(f"{type(exc).__name__}: {exc}"[:300]) from exc
    if cfg["min_rr"] is None:
        raise PicksConfigError("min reward:risk is not set (picks.selection.min_rr or risk.yaml entry.min_risk_reward)")
    return cfg

"""T-3460 (13 Nov 2026: the owner bought RADICO 26 NOV 4750 CE for the RADICO 4650 CE idea, on budget): a trade on a
nearby strike of an idea's option.

The one rule, used by the trades service (trades/idea_match.py: the idea a leg came from, the Trades file) and the ideas
service (ideas/ideas/personal_match.py: the idea's taken status, paper vs real):
  * both are options (CE / PE) whose Kite tradingsymbols parse (shared.contracts.kite_names.parse_tradingsymbol);
  * same underlying, same option type and the same expiry (style, year, month, and the day of a weekly);
  * a different strike at most ``tracker.nearby_strike_max_steps`` strike steps away. The step is the underlying's
    ``strike_step`` in config/instruments.yaml (the indices), else ``tracker.nearby_strike_fallback_step_pct`` of the
    idea's strike (a stock: its NSE strike interval is not in any read here). Steps are rounded to the nearest whole.
Side and time are the callers' own rules. A nearby match is always labelled NEARBY_STRIKE ("from the <idea> idea, other
strike"), never as the exact idea, and its fill price is never compared with the idea's entry (another strike's
premium). Both values are ARCHITECT choices, UNCALIBRATED (registry alerts.personal_nearby_strike_*). Pure apart from
``load_rule`` (one config read)."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from shared.contracts.kite_names import format_strike, parse_tradingsymbol

CONFIG_DIR = Path(__file__).resolve().parents[2] / "config"
NEARBY = "NEARBY_STRIKE"


def load_rule(config_dir: Path | None = None) -> dict:
    """{"max_steps": int >= 0, "fallback_step_pct": float > 0, "steps": {option root: strike step}}."""
    from config_cache import load_yaml
    root = config_dir or CONFIG_DIR
    raw = ((load_yaml(root / "tracker.yaml") or {}).get("tracker")) or {}
    max_steps, pct = int(raw["nearby_strike_max_steps"]), float(raw["nearby_strike_fallback_step_pct"])
    if max_steps < 0 or pct <= 0:
        raise ValueError(f"config/tracker.yaml nearby_strike_max_steps >= 0 and nearby_strike_fallback_step_pct > 0, "
                         f"got {max_steps}, {pct}")
    steps = {}
    for row in (load_yaml(root / "instruments.yaml") or {}).get("instruments") or []:
        if isinstance(row, dict) and row.get("strike_step") and (row.get("option_root") or row.get("underlying")):
            steps[str(row.get("option_root") or row.get("underlying")).upper()] = float(row["strike_step"])
    return {"max_steps": max_steps, "fallback_step_pct": pct, "steps": steps}


def _option(symbol: Any) -> dict | None:
    parsed = parse_tradingsymbol(str(symbol or ""))
    return parsed if parsed and parsed.get("option_type") in {"CE", "PE"} and parsed.get("strike") else None


def nearby(idea_symbol: Any, trade_symbol: Any, rule: dict | None) -> dict | None:
    """{"steps", "idea_strike", "trade_strike", "label"} when the trade's option is a nearby strike of the idea's
    (module docstring), else None (the same contract, another series, or too far). ``rule`` None: never."""
    if not rule or str(idea_symbol or "").upper() == str(trade_symbol or "").upper():
        return None
    a, b = _option(idea_symbol), _option(trade_symbol)
    if not a or not b or any(a[k] != b[k] for k in ("underlying", "option_type", "style", "year", "month", "day")):
        return None
    step = rule["steps"].get(a["underlying"]) or a["strike"] * rule["fallback_step_pct"] / 100
    steps = round(abs(b["strike"] - a["strike"]) / step) if step > 0 else None
    if steps is None or not 0 < steps <= rule["max_steps"]:
        return None
    idea_name = f"{a['underlying']} {format_strike(a['strike'])} {a['option_type']}"
    return {"steps": steps, "idea_strike": a["strike"], "trade_strike": b["strike"],
            "label": f"from the {idea_name} idea, other strike ({format_strike(b['strike'])})"}

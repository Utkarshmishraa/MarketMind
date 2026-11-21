"""Stage 0 of D-015 (owner 21 Nov 2026: approved, stage 0 only): the risk engine for a would-be order.

PURE: ``assess`` reads only what it is given (no I/O, no clock, no store). ``build_limits`` / ``load_limits`` turn the config
into the limits. The dry-run recorder (trades/dry_run_book.py) calls ``assess`` for EVERY order it builds and stores the
verdict beside the request; a blocked entry is refused (REFUSED, request kept). It sizes nothing and sends nothing. D-006
(personal limits are advisory) and D-013 stay as they are for alerts and cards: the order path is the one place a limit blocks,
as D-015 states.

Limits (all from config, never a literal here):
  capital, risk per trade, heat cap, daily loss limit   config/paper_capital.yaml (the owner's 1 to 5 lakh scenarios; the
                                                        default 1 lakh is the owner's first real capital). Risk per trade is an
                                                        OWNER CHOICE (0.25-0.5 %); heat cap and daily loss limit are
                                                        UNCALIBRATED (no exchange, SEBI or broker source sets them).
  drawdown halt, max open lots, kill switch             tracker.pre_trade in config/tracker.yaml; UNCALIBRATED proposals
                                                        (docs/ARCHITECTURE.md section 14.4; G2.9 proposes 10 % peak to trough).

Rules (an ENTRY is checked; a STOP or an EXIT reduces risk and is exempt, but the verdict still records it):
  kill switch on -> refused; drawdown from the peak at or past the halt -> refused (a halt the owner re-arms); the day's booked
  loss at or past the daily limit -> refused; the trade's risk (stop distance x quantity) above the per-trade budget -> refused;
  open risk + this trade above the heat cap -> refused; open lots + this trade above the max -> refused.
  A MISSING input (no stop, no state) is a FAIL, never a pass."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from shared.contracts.numeric import parse_number

PASS, FAIL = "PASS", "FAIL"
TRACKER_PATH = Path(__file__).resolve().parents[1] / "config" / "tracker.yaml"
CAPITAL_PATH = Path(__file__).resolve().parents[1] / "config" / "paper_capital.yaml"
LABEL = ("UNCALIBRATED: heat cap, daily loss limit, drawdown halt and max open lots are proposals, not market rules; risk per "
         "trade is the owner's choice (0.25-0.5 %); capital is a paper scenario (config/paper_capital.yaml)")

KILL, DRAWDOWN, DAY_LOSS = "RISK_KILL_SWITCH", "RISK_DRAWDOWN_HALT", "RISK_DAILY_LOSS"
PER_TRADE, HEAT, OPEN_LOTS, INPUT_MISSING = "RISK_PER_TRADE", "RISK_HEAT_CAP", "RISK_OPEN_LOTS", "RISK_INPUT_MISSING"
TEXT = {
    KILL: "the risk kill switch is on: no new entry",
    DRAWDOWN: "the simulated drawdown reached the halt: no new entry until the owner re-arms",
    DAY_LOSS: "the day's booked loss reached the daily loss limit: no new entry today",
    PER_TRADE: "this trade's risk (stop distance x quantity) is above the per-trade risk budget",
    HEAT: "the open risk plus this trade would pass the heat cap",
    OPEN_LOTS: "the open lots plus this trade would pass the maximum",
    INPUT_MISSING: "a risk input is missing (no stop or no state): fail closed",
}
_PRE_KEYS = ("drawdown_halt_pct", "max_open_lots", "own_orders_per_minute", "own_orders_per_day",
             "max_modifications_per_order")


def _positive(value: Any) -> float | None:
    number = parse_number(value) if not isinstance(value, bool) else None
    return number if number is not None and number > 0 else None


def build_limits(capital_cfg: Any, pre_trade: Any, capital: float | None = None) -> dict | None:
    """The limits for one capital (default: the scenario the owner starts with), or None when anything is missing or invalid
    (fail closed). ``capital_cfg`` = paper_capital.yaml ``paper_capital``; ``pre_trade`` = tracker.yaml ``tracker.pre_trade``."""
    if not isinstance(capital_cfg, dict) or not isinstance(pre_trade, dict) or not isinstance(pre_trade.get("kill_switch"), bool):
        return None
    scenarios = [_positive(x) for x in capital_cfg.get("scenarios_rupees") or []]
    chosen = _positive(capital if capital is not None else capital_cfg.get("default_rupees"))
    pcts = {k: _positive(capital_cfg.get(k)) for k in ("risk_per_trade_pct", "heat_cap_pct", "daily_loss_limit_pct")}
    pre = {k: _positive(pre_trade.get(k)) for k in _PRE_KEYS}
    if not scenarios or None in scenarios or chosen is None or None in pcts.values() or None in pre.values():
        return None
    if pcts["risk_per_trade_pct"] > 1 or pre["max_open_lots"] != int(pre["max_open_lots"]) or pre["drawdown_halt_pct"] >= 100:
        return None
    return {"capital_rupees": chosen, "scenarios_rupees": scenarios, **pcts, "kill_switch": pre_trade["kill_switch"],
            "risk_budget_rupees": round(chosen * pcts["risk_per_trade_pct"] / 100, 2),
            "heat_cap_rupees": round(chosen * pcts["heat_cap_pct"] / 100, 2),
            "loss_limit_today_rupees": round(chosen * pcts["daily_loss_limit_pct"] / 100, 2),
            "drawdown_halt_pct": pre["drawdown_halt_pct"],
            "drawdown_halt_rupees": round(chosen * pre["drawdown_halt_pct"] / 100, 2),
            "max_open_lots": int(pre["max_open_lots"]), "own_orders_per_minute": int(pre["own_orders_per_minute"]),
            "own_orders_per_day": int(pre["own_orders_per_day"]),
            "max_modifications_per_order": int(pre["max_modifications_per_order"]), "label": LABEL}


def load_limits(capital: float | None = None, tracker_path: Path | str | None = None,
                capital_path: Path | str | None = None) -> dict | None:
    """The limits from config/tracker.yaml and config/paper_capital.yaml, or None (missing or invalid: fail closed)."""
    from config_cache import load_yaml_view
    try:
        pre = ((load_yaml_view(tracker_path or TRACKER_PATH) or {}).get("tracker") or {}).get("pre_trade")
        cap = (load_yaml_view(capital_path or CAPITAL_PATH) or {}).get("paper_capital")
    except (OSError, ValueError):
        return None
    return build_limits(cap, pre, capital)


def _c(name: str, ok: bool, code: str, value: Any, limit: Any, detail: str, label: str) -> dict:
    return {"check": name, "result": PASS if ok else FAIL, "code": None if ok else code, "value": value, "limit": limit,
            "label": label, "detail": detail}


def _missing(name: str, what: str) -> dict:
    return _c(name, False, INPUT_MISSING, None, None, f"{what} is missing", "fail closed")


def assess(order: dict, state: dict | None, limits: dict | None) -> dict:
    """The verdict for one would-be order. ``order`` {leg, risk_rupees, lots}; ``state`` {kill_switch, loss_today_rupees,
    drawdown_rupees, open_risk_rupees, open_lots} (all required for an entry); ``limits`` from ``build_limits``. Returns
    {allowed, refusal, exempt, checks, inputs, limits}."""
    if limits is None:
        return {"allowed": False, "refusal": INPUT_MISSING, "exempt": False, "inputs": {}, "limits": None,
                "checks": [_missing("limits", "the risk limits")]}
    state = state or {}
    cut = {k: limits[k] for k in ("capital_rupees", "risk_budget_rupees", "heat_cap_rupees", "loss_limit_today_rupees",
                                  "drawdown_halt_rupees", "max_open_lots", "label")}
    if str(order.get("leg") or "").upper() != "ENTRY":
        check = _c("risk_reducing", True, "", None, None, "a stop or an exit reduces risk: exempt from the entry limits",
                   "design rule")
        return {"allowed": True, "refusal": None, "exempt": True, "checks": [check], "limits": cut,
                "inputs": {"leg": str(order.get("leg") or "")}}
    risk, lots = parse_number(order.get("risk_rupees")), parse_number(order.get("lots"))
    inputs = {"risk_rupees": risk, "lots": lots, **{k: state.get(k) for k in (
        "kill_switch", "loss_today_rupees", "drawdown_rupees", "open_risk_rupees", "open_lots")}}
    checks: list[dict] = []
    kill = state.get("kill_switch")
    checks.append(_c("kill_switch", kill is False, KILL, kill, False, "off" if kill is False else "on", "owner switch")
                  if isinstance(kill, bool) else _missing("kill_switch", "the kill switch state"))
    for name, code, key, limit, text, label in (
            ("drawdown_halt", DRAWDOWN, "drawdown_rupees", limits["drawdown_halt_rupees"], "drawdown", "UNCALIBRATED"),
            ("daily_loss", DAY_LOSS, "loss_today_rupees", limits["loss_limit_today_rupees"], "day loss", "UNCALIBRATED")):
        value = parse_number(state.get(key))
        checks.append(_missing(name, text) if value is None else
                      _c(name, value < limit, code, round(value, 2), limit, f"{text} {value:,.2f} against {limit:,.2f}", label))
    checks.append(_missing("per_trade_risk", "the stop distance (no valid stop)") if risk is None or risk <= 0 else
                  _c("per_trade_risk", risk <= limits["risk_budget_rupees"], PER_TRADE, round(risk, 2),
                     limits["risk_budget_rupees"], f"risk {risk:,.2f} against the budget {limits['risk_budget_rupees']:,.2f}",
                     "OWNER CHOICE (0.25-0.5 %)"))
    open_risk = parse_number(state.get("open_risk_rupees"))
    checks.append(_missing("heat_cap", "the open risk") if open_risk is None or risk is None else
                  _c("heat_cap", open_risk + risk <= limits["heat_cap_rupees"], HEAT, round(open_risk + risk, 2),
                     limits["heat_cap_rupees"], f"open {open_risk:,.2f} + this {risk:,.2f} against {limits['heat_cap_rupees']:,.2f}",
                     "UNCALIBRATED"))
    open_lots = parse_number(state.get("open_lots"))
    checks.append(_missing("max_open_lots", "the open lots") if open_lots is None or lots is None else
                  _c("max_open_lots", open_lots + lots <= limits["max_open_lots"], OPEN_LOTS, open_lots + lots,
                     limits["max_open_lots"], f"open {open_lots:g} + this {lots:g} against {limits['max_open_lots']}",
                     "UNCALIBRATED"))
    refusal = next((c["code"] for c in checks if c["result"] == FAIL), None)
    return {"allowed": refusal is None, "refusal": refusal, "exempt": False, "checks": checks, "inputs": inputs, "limits": cut}

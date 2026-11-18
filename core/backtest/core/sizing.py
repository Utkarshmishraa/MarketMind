"""T-4129: the sizing rule of the backtest reports (20 Nov 2026 backtest quant study, section 4-5 and "What sizing to use").

- Every family's results are also reported at fixed-fraction risk per trade: each trade risks ``fraction`` of the
  running equity (backtest.yaml ``sizing.equity_rupees`` at the start, settings registry ops.backtest_sizing, an owner
  preference), and returns its own R multiple (net rupees / its initial risk) times that risk, in trade order.
- Kelly is information only: a quarter of the win/loss Kelly fraction (f* = p - (1 - p) / b), and 0 while the family's
  deflated Sharpe grade (T-4127, certify.dsr_families) is not a pass: no proven edge, no Kelly.
- Martingale or doubling sizing is refused (``SizingRefused``) wherever a config asks for it: in the study doubling
  after a loss ruined 2-100 % of one-year paths.

Reports only: no alert, gate or approval reads this (D-013); the live quantity rules are unchanged.
"""
from __future__ import annotations

import re
from collections import defaultdict
from typing import Any, Iterable

SIZING_LABEL = ("Fixed-fraction risk per trade on the owner's preferred equity figure (settings registry "
                "ops.backtest_sizing); report only, never a gate or an alert size")
KELLY_LABEL = ("Kelly fraction, information only: a quarter of the win/loss Kelly f* = p - (1 - p) / b, and 0 while the "
               "deflated Sharpe test says no proven edge")
_MARTINGALE = re.compile(r"martingale|doubl|double[_ -]?(up|down|after|on)", re.IGNORECASE)
_SIZING_KEY = re.compile(r"siz|stake|martingale|after_loss|on_loss|progression", re.IGNORECASE)


class SizingRefused(ValueError):
    """A config asks for martingale or doubling sizing."""


def refuse_martingale(config: Any, where: str = "config") -> None:
    """Raise SizingRefused when any sizing-like key of ``config`` (nested anywhere) asks for martingale or doubling:
    a value naming it, a truthy ``martingale`` key, or a loss multiplier above 1."""
    def walk(node: Any, path: str) -> None:
        if isinstance(node, dict):
            for key, value in node.items():
                here = f"{path}.{key}"
                k = str(key)
                if _SIZING_KEY.search(k):
                    if "martingale" in k.lower() and value not in (None, False, 0, "", "off", "none"):
                        _refuse(here, value)
                    if re.search(r"after_loss|on_loss", k, re.IGNORECASE) and isinstance(value, (int, float)) \
                            and not isinstance(value, bool) and value > 1:
                        _refuse(here, value)
                    for text in _strings(value):
                        if _MARTINGALE.search(text):
                            _refuse(here, text)
                walk(value, here)
        elif isinstance(node, list):
            for i, value in enumerate(node):
                walk(value, f"{path}[{i}]")

    walk(config, where)


def _strings(value: Any) -> Iterable[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for v in value.values():
            yield from _strings(v)
    elif isinstance(value, list):
        for v in value:
            yield from _strings(v)


def _refuse(path: str, value: Any) -> None:
    raise SizingRefused(f"{path} = {value!r}: martingale or doubling sizing is refused (T-4129: raising the stake after "
                        "a loss ruined 2-100 % of one-year paths in the backtest quant study); use fixed-fraction risk")


def settings(config: dict) -> dict:
    """backtest.yaml ``sizing`` (equity_rupees, risk_fractions, kelly_cap); refuses martingale first."""
    refuse_martingale(config, "backtest.yaml")
    cfg = config.get("sizing") or {}
    for key in ("equity_rupees", "risk_fractions", "kelly_cap"):
        if cfg.get(key) is None:
            raise ValueError(f"backtest.yaml sizing.{key} is missing")
    return cfg


def trade_r(trade: dict) -> float | None:
    risk, net = trade.get("risk_rupees"), trade.get("net_rupees")
    try:
        risk = float(risk)
        return float(net) / risk if net is not None and risk > 0 else None
    except (TypeError, ValueError):
        return None


def _order(trade: dict) -> tuple:
    return (str(trade.get("session") or ""), str(trade.get("entry_at") or ""), str(trade.get("symbol") or ""))


def fixed_fraction(rs: list[float], equity: float, fraction: float) -> dict:
    """Equity path when every trade risks ``fraction`` of the running equity: end equity, return and max drawdown."""
    value = peak = float(equity)
    worst = 0.0
    for r in rs:
        value = max(value + value * fraction * r, 0.0)
        peak = max(peak, value)
        if peak > 0:
            worst = max(worst, (peak - value) / peak)
    return {"risk_fraction": fraction, "trades": len(rs), "start_equity_rupees": round(float(equity), 2),
            "end_equity_rupees": round(value, 2), "return_pct": round((value / equity - 1) * 100, 2) if equity else None,
            "max_drawdown_pct": round(worst * 100, 2)}


def kelly(rs: list[float], proven: bool, cap: float) -> dict:
    """Information only: ``cap`` (a quarter) of the win/loss Kelly fraction, 0 without a proven edge or a positive f*."""
    wins = [r for r in rs if r > 0]
    losses = [-r for r in rs if r < 0]
    base = {"label": KELLY_LABEL, "cap": cap, "information_only": True}
    if not wins or not losses:
        return {**base, "fraction": 0.0, "reason": "needs both winning and losing trades"}
    p, b = len(wins) / len(rs), (sum(wins) / len(wins)) / (sum(losses) / len(losses))
    full = p - (1 - p) / b
    if not proven:
        return {**base, "fraction": 0.0, "win_rate": round(p, 4), "payoff": round(b, 4),
                "reason": "no proven edge (deflated Sharpe test): no Kelly"}
    return {**base, "fraction": round(max(full, 0.0) * cap, 4), "win_rate": round(p, 4), "payoff": round(b, 4),
            **({"reason": "Kelly f* is not positive"} if full <= 0 else {})}


def family_sizing(trades: list[dict], config: dict, dsr_rows: list[dict] | None = None) -> dict:
    """Per (family, layer): the trades in order at each configured fixed fraction, and the Kelly information."""
    cfg = settings(config)
    equity = float(cfg["equity_rupees"])
    fractions = [float(f) for f in cfg["risk_fractions"]]
    cap = float(cfg["kelly_cap"])
    if not 0 < cap <= 0.25:
        raise ValueError(f"backtest.yaml sizing.kelly_cap {cap} must be above 0 and at most a quarter")
    from backtest.core.certify import DSR_PASS
    proven = {(r.get("family"), r.get("layer")) for r in dsr_rows or [] if r.get("grade") == DSR_PASS}
    groups: dict[tuple, list[dict]] = defaultdict(list)
    for t in trades:
        if t.get("family"):
            groups[(t["family"], t.get("layer"))].append(t)
    rows = []
    for (family, layer), rows_in in sorted(groups.items(), key=lambda kv: (kv[0][0], str(kv[0][1]))):
        rs = [r for r in (trade_r(t) for t in sorted(rows_in, key=_order)) if r is not None]
        rows.append({"family": family, "layer": layer, "trades": len(rows_in), "trades_sized": len(rs),
                     "skipped_no_risk": len(rows_in) - len(rs),
                     "fixed_fraction": [fixed_fraction(rs, equity, f) for f in fractions],
                     "kelly": kelly(rs, (family, layer) in proven, cap)})
    return {"label": SIZING_LABEL, "equity_rupees": equity, "equity_basis": "owner preference (ops.backtest_sizing)",
            "risk_fractions": fractions, "families": rows}


def format_lines(block: dict) -> list[str]:
    lines = [f"  sizing (report only; fixed-fraction risk on Rs {block['equity_rupees']:,.0f}, "
             f"{block['equity_basis']}; Kelly information only):"]
    for row in block.get("families") or []:
        parts = ", ".join(f"{p['risk_fraction'] * 100:g}%: return {p['return_pct']}% max DD {p['max_drawdown_pct']}%"
                          for p in row["fixed_fraction"])
        k = row["kelly"]
        lines.append(f"    {row['family']:<19} {str(row['layer']):<17} n={row['trades_sized']:<5} {parts}; "
                     f"Kelly shown {k['fraction']}" + (f" ({k['reason']})" if k.get("reason") else ""))
    return lines

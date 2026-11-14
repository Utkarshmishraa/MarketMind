"""T-2997 (6 Nov 2026 option pricing benchmark, T-2647): MODELLED option premiums are too kind to the trades. On 1,191
REAL_OPTION trades relabelled on the same minutes and costs the model's premiums gave about Rs 180 a trade more than the
recorded Kite premiums (95 % interval +94 .. +261); the STAGED families' sign turns within +-20 % IV and all stock
trades flip from a loss to a gain. So a figure from a MODELLED layer is an UPPER BOUND of what the recorded prices
would have shown, and every reader that shows or uses one says so in the same words, from here.

The benchmark figures are ONE config value (backtest.yaml ``modelled_premium_benchmark``, settings registry
``backtest.modelled_premium_benchmark``). T-3009: the idea-type proof rule (ideas.ideas.card_readiness.type_proof)
takes ``model_gain_rs_per_trade`` off every modelled trade, read from the ``benchmark`` each label carries. Otherwise
DISPLAY ONLY: nothing here passes, certifies, ranks or sizes anything; a
MODELLED layer still only holds at the gate and is never certified (backtest.core.gate_rules.screen_only, T-497). A
benchmark block that cannot be read still labels the figure an upper bound (the label never disappears with the
number). Not in the gate cache version (this module is outside the backtest's import closure, T-1358).
"""
from __future__ import annotations

import logging
from typing import Any, Iterable

log = logging.getLogger(__name__)   # routed through shared.observability by the service setup

UPPER_BOUND = "UPPER_BOUND"
MEASURED, THIN = "MEASURED", "THIN"   # T-3365: a by_row split with / without the sample (haircut_split.MIN_*)
LABEL = "Modelled option prices: an upper bound"


def _number(value: Any) -> float | None:
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    return v if v == v and v not in (float("inf"), float("-inf")) else None


def benchmark(config: dict | None = None) -> dict | None:
    """The benchmark block as {measured_on, trades, model_gain_rs_per_trade, ci95_rs_per_trade}, or None when it is
    missing or not a number (``config``: a parsed backtest.yaml, default the file)."""
    try:
        if config is None:
            from backtest.core import load_config
            config = load_config()
        block = (config or {}).get("modelled_premium_benchmark") or {}
        gain = _number(block.get("model_gain_rs_per_trade"))
        ci = [_number(v) for v in (block.get("ci95_rs_per_trade") or [])]
        if gain is None:
            return None
        by_row = {}
        for key, cell in (block.get("by_row") or {}).items():
            value = _number((cell or {}).get("model_gain_rs_per_trade"))
            if value is None:
                continue   # an unreadable split falls back to the pooled figure (never below it)
            by_row[str(key)] = {"model_gain_rs_per_trade": value, "trades": cell.get("trades"),
                                "sessions": cell.get("sessions"), "basis": str(cell.get("basis") or THIN),
                                "ci95_rs_per_trade": cell.get("ci95_rs_per_trade")}
        return {"measured_on": str(block.get("measured_on") or "") or None,
                "trades": int(block["trades"]) if _number(block.get("trades")) is not None else None,
                "model_gain_rs_per_trade": gain,
                "ci95_rs_per_trade": ci if len(ci) == 2 and None not in ci else None, "by_row": by_row}
    except Exception as exc:  # noqa: BLE001 - display only: the label stays, the figure is stated unknown
        log.warning("modelled_benchmark_unreadable error=%s", type(exc).__name__)
        return None


def row_haircut(bench: dict | None, family: str | None, side: str | None) -> dict | None:
    """T-3365: the haircut of one backtest row (FAMILY|SIDE) as {rs_per_trade, basis, key, trades}, None when the
    benchmark cannot be read (the proof rule then fails closed). A MEASURED split (enough trades and sessions,
    backtest.tools.haircut_split) larger than the pooled figure is the row's figure; a THIN, missing or smaller split
    keeps the pooled figure (a haircut never loosens the proof rule on an in-sample split), named UNCALIBRATED when
    the row has no measured split of its own."""
    if not bench:
        return None
    pooled = _number(bench.get("model_gain_rs_per_trade"))
    if pooled is None or pooled < 0:
        return None
    key = f"{family}|{side}"
    cell = (bench.get("by_row") or {}).get(key)
    if cell and cell.get("basis") == MEASURED and cell["model_gain_rs_per_trade"] > pooled:
        return {"rs_per_trade": cell["model_gain_rs_per_trade"], "basis": MEASURED, "key": key,
                "trades": cell.get("trades")}
    return {"rs_per_trade": pooled, "key": key, "trades": (cell or {}).get("trades"),
            "basis": "POOLED" if cell and cell.get("basis") == MEASURED else "POOLED_UNCALIBRATED"}


def text_of(bench: dict | None) -> str:
    """'Modelled option prices: an upper bound (recorded prices lost ₹180 more per trade)', in plain words."""
    from shared.contracts.money import rupees
    if not bench:
        return f"{LABEL} (the benchmark against recorded prices could not be read)"
    ci = bench.get("ci95_rs_per_trade")
    likely = f", likely {rupees(ci[0])} to {rupees(ci[1])}" if ci else ""
    return f"{LABEL} (recorded prices lost {rupees(bench['model_gain_rs_per_trade'])} more per trade{likely})"


def is_modelled(layer: str | None) -> bool:
    """True for a MODELLED layer key ("MODELLED|5minute") or the bare type ("MODELLED")."""
    from backtest.core.gate_rules import layer_type
    return layer_type(layer) == "MODELLED"


def upper_bound(layers: Iterable[str | None] | str | None, bench: dict | None = None,
                config: dict | None = None) -> dict | None:
    """The label of a figure built from ``layers`` (one layer key or several): None when no layer is MODELLED (a
    REAL_OPTION or EQUITY figure is not bounded by the model), else {state UPPER_BOUND, text, benchmark}.
    ``bench``: an already read :func:`benchmark` (callers that label many rows read it once)."""
    many = [layers] if isinstance(layers, str) or layers is None else list(layers)
    if not any(is_modelled(layer) for layer in many):
        return None
    got = bench if bench is not None else benchmark(config)
    return {"state": UPPER_BOUND, "text": text_of(got), "benchmark": got}

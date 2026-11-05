"""T-1586 (quant review 24 Oct 2026 #6): one status word per idea, SKIP by default, with three facts. DISPLAY ONLY.

The word comes from the backtest gate's frozen verdict on the card (``payload.backtest_gate``, backtest_gate.evaluate),
never from a score of its own, and it changes nothing: no gate, routing, approval, alert or sound reads it (D-006,
D-008, D-009). The Desk list rows carry the word and reason (for_list, /monitor?view=desk); the case file's detail
read carries the full block with the three facts.

* ELIGIBLE  the gate's verdict is ELIGIBLE (a regime-matched cell that meets every minimum: expectancy after costs,
            its interval, stressed expectancy, fresh cache, real evidence for options).
* PAPER     not eligible, but the cell's expectancy after costs is zero or better: the edge is not proven yet, so the
            idea is for the paper track (its reason is written).
* SKIP      the default: no verdict, no evaluated cell, or an expectancy after costs below zero (its reason is written).

The three facts, each with its basis and never invented (a missing figure says so):
* expected rupees per lot after costs, with its range, number of past trades and the data basis (REAL / MODELLED);
* the loss at the stop for 1 lot (all in: costs and slippage), and with a bad fill: the slippage multiplied by the
  gate's own stress (backtest.yaml gate_cache.cost_stress_multiplier, UNCALIBRATED, the stressed-expectancy stress,
  read through ideas.held_track.stress_multiplier);
* the win rate (T1 reached) against the break-even win rate of the same cell.

T-2887 (live 5 Nov, MUTHOOTFIN: "this cell wins 0%", "₹2,062 per lot (1 past trades)"): a cell with fewer trades than
the one reporting floor (validation.yaml reporting.min_n, the floor backtest.baseline reads and the T-935 / FT-42 rule
the Desk's btTooFew applies to backtest blocks) says "too few trades to judge (n=N)" instead of its rupee figure and
win rate; the word stays what the gate's verdict gives (SKIP by default), only the figures are not stated as fact.

Decision support only: nothing here approves, sizes or orders anything.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

VALIDATION_PATH = Path(__file__).resolve().parents[2] / "config" / "validation.yaml"

SKIP, PAPER, ELIGIBLE = "SKIP", "PAPER", "ELIGIBLE"
WORDS = {SKIP: "Skip", PAPER: "Paper", ELIGIBLE: "Eligible"}


def _num(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value != value or abs(value) == float("inf"):
        return None
    return float(value)


def rupees(value: float) -> str:
    return f"{'−' if value < 0 else ''}₹{abs(round(value)):,.0f}"


def _rate(value: float) -> float:
    """A rate as a fraction (the gate stores fractions; a value above 1 is a percent)."""
    return value / 100 if value > 1 else value


def basis_of(verdict: dict) -> str:
    layer = str(verdict.get("layer") or "")
    kind = layer.split("|", 1)[0] if layer else ""
    return {"REAL_OPTION": "real option prices", "MODELLED": "modelled", "EQUITY": "real stock prices"}.get(
        kind, kind.lower().replace("_", " ") or "basis unknown")


def min_trades() -> int:
    """The one floor below which no rate or expectancy is shown as fact (validation.yaml reporting.min_n, the key
    backtest.baseline reads; read here from the file, so ideas imports no research code for it)."""
    from config_cache import load_yaml
    return int((load_yaml(VALIDATION_PATH) or {})["reporting"]["min_n"])


def too_few(verdict: dict) -> str | None:
    """'too few trades to judge (n=N)' when the verdict's cell has fewer trades than min_trades(), else None."""
    n = verdict.get("n")
    if not isinstance(n, (int, float)) or isinstance(n, bool):
        return None
    return f"too few trades to judge (n={int(n):,})" if n < min_trades() else None


def status_of(verdict: dict | None) -> tuple[str, str | None]:
    """(status, reason): the word and, for a non-eligible idea, the written reason."""
    if not isinstance(verdict, dict) or verdict.get("verdict") in (None, "N/A"):
        return SKIP, "no backtest verdict on this card"
    if verdict.get("verdict") == ELIGIBLE:
        return ELIGIBLE, None
    reason = verdict.get("reason") or verdict.get("code") or "the backtest gate holds it"
    exp = _num(verdict.get("expectancy"))
    if exp is None:
        return SKIP, f"no expectancy after costs: {reason}"
    few = too_few(verdict)
    if few:
        return (SKIP if exp < 0 else PAPER), f"{few}: {reason}"
    if exp < 0:
        return SKIP, f"loses {rupees(-exp)} per lot after costs in the backtest: {reason}"
    return PAPER, f"edge not proven yet: {reason}"


def expected_fact(verdict: dict | None) -> str:
    v = verdict if isinstance(verdict, dict) else {}
    exp = _num(v.get("expectancy"))
    if exp is None:
        return "unknown (no evaluated backtest cell)"
    few = too_few(v)
    if few:
        return f"{few}, minimum {min_trades()}; {basis_of(v)}"
    lo, hi, n = _num(v.get("ci_low")), _num(v.get("ci_high")), v.get("n")
    span = f"range {rupees(lo)} to {rupees(hi)}; " if lo is not None and hi is not None else ""
    count = f"{int(n):,} past trades, " if isinstance(n, (int, float)) and not isinstance(n, bool) else ""
    return f"{rupees(exp)} per lot ({span}{count}{basis_of(v)})"


def stop_fact(sizing: dict | None, stress: float | None) -> str:
    s = sizing if isinstance(sizing, dict) else {}
    all_in, slip = _num(s.get("loss_per_lot_all_in")), _num(s.get("slippage_per_lot"))
    at_stop = all_in if all_in is not None else _num(s.get("loss_per_lot_at_stop"))
    if at_stop is None:
        return "unknown (no sizing on this card)"
    base = f"you lose {rupees(at_stop)} for 1 lot{' (costs and slippage in)' if all_in is not None else ' (before costs)'}"
    if all_in is None or slip is None or stress is None:
        return f"{base}; with a bad fill: unknown (no slippage figure)"
    return f"{base}; with a bad fill {rupees(all_in + slip * (stress - 1))} (slippage x{stress:g}, UNCALIBRATED)"


def win_fact(verdict: dict | None) -> str:
    v = verdict if isinstance(verdict, dict) else {}
    t1, be = _num(v.get("t1_rate")), _num(v.get("break_even_t1_rate"))
    if t1 is None or be is None:
        return "unknown (the cell has no win rate or break-even)"
    few = too_few(v)
    if few:
        return f"{few}: break-even needs {_rate(be):.0%} wins; the cell's own rate is not shown"
    return f"break-even needs {_rate(be):.0%} wins; this cell wins {_rate(t1):.0%}"


def for_list(verdict: dict | None) -> dict:
    """What a Desk list row shows: the word and its reason (the tooltip). The three facts are the case file's, on the
    detail read (GET /inbox/{event_id}); a list body carrying them per card broke the /monitor size budget (T-566)."""
    status, reason = status_of(verdict)
    return {"status": status, "word": WORDS[status], "reason": reason}


def idea_status(verdict: dict | None, sizing: dict | None, stress: float | None) -> dict:
    """The display block of one card (the detail read): {status, word, reason, lines: [{k, v}], basis}."""
    head = for_list(verdict)
    status, reason = head["status"], head["reason"]
    lines = [{"k": "Status", "v": WORDS[status] + (f": {reason}" if reason else "")},
             {"k": "Expected after costs", "v": expected_fact(verdict)},
             {"k": "At the stop", "v": stop_fact(sizing, stress)},
             {"k": "Wins vs break-even", "v": win_fact(verdict)}]
    return {**head, "lines": lines,
            "basis": "DISPLAY ONLY: the backtest gate's verdict on this card; changes no gate, alert or approval"}


def stress() -> float | None:
    """The gate's own bad-fill stress (backtest.yaml gate_cache.cost_stress_multiplier); None when unreadable."""
    from ideas.held_track import stress_multiplier
    try:
        return stress_multiplier()
    except (OSError, KeyError, TypeError, ValueError):
        return None

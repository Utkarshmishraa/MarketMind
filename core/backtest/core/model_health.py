"""T-497 model-health measures for the backtest gate (review 05 section 10 recommendation 7, section 14 items 18-19).

Pure functions, no I/O, nothing wired into routing yet:

* :func:`decay_status` - the decay monitor. A certified cell is SUSPENDED when the expectancy of its trailing window
  of REAL trades falls below the backtest confidence-interval low of that cell. MODELLED rows never count: modelled
  evidence may only hold (``backtest.core.gate_rules.screen_only``), so it can neither keep a cell alive nor
  suspend it. Too few real trades is INSUFFICIENT_SAMPLE, never ACTIVE by default.
* :func:`model_error` - MODELLED versus REAL_OPTION net P&L on the same entries (same underlying, family, side,
  session and entry time; ``interval`` names the MODELLED bar basis): the Black-Scholes model error the 05 review asks to report every day.

The trailing window has no primary-source value: 50 is the review 05 starting value (section 10 recommendation 7),
UNCALIBRATED, and every caller passes it explicitly. Decision support only: nothing here sizes, approves, routes or
places an order.
"""
from __future__ import annotations

from statistics import fmean
from typing import Any, Iterable

from backtest.core.gate_rules import screen_only

ACTIVE, SUSPENDED, INSUFFICIENT, UNAVAILABLE = "ACTIVE", "SUSPENDED", "INSUFFICIENT_SAMPLE", "UNAVAILABLE"
REVIEW_05_TRAILING_TRADES = 50      # UNCALIBRATED starting value (docs/reviews/2026-10/05-trading-domain.md section 10)


def _layer(row: dict) -> str | None:
    if row.get("layer") and row.get("interval"):
        return f"{row['layer']}|{row['interval']}"
    return row.get("layer")


def _order(row: dict) -> tuple:
    return (str(row.get("session") or ""), str(row.get("entry_at") or ""))


def decay_status(ci_low: float | None, trades: Iterable[dict], window: int) -> dict[str, Any]:
    """Decay verdict of one certified cell from its realised trades (dicts with ``net_rupees``, ``session``,
    ``entry_at`` and ``layer`` / ``interval``). Only real rows with a net figure count, in time order; the last
    ``window`` of them are compared with the cell's backtest ``ci_low``."""
    if int(window) < 1:
        raise ValueError("window must be >= 1")
    rows = list(trades)
    modelled = [r for r in rows if screen_only(_layer(r))]
    real = sorted((r for r in rows if not screen_only(_layer(r)) and r.get("net_rupees") is not None), key=_order)
    tail = real[-int(window):]
    out: dict[str, Any] = {"window": int(window), "window_basis": "UNCALIBRATED", "ci_low": ci_low,
                           "real_trades": len(real), "trailing_n": len(tail), "excluded_modelled": len(modelled),
                           "trailing_expectancy": round(fmean(float(r["net_rupees"]) for r in tail), 2) if tail else None,
                           "evidence": "REAL"}
    if ci_low is None:
        return {**out, "status": UNAVAILABLE, "detail": "cell has no backtest confidence-interval low"}
    if len(tail) < int(window):
        return {**out, "status": INSUFFICIENT, "detail": f"{len(tail)} real trades < window {int(window)}"}
    if out["trailing_expectancy"] < float(ci_low):
        return {**out, "status": SUSPENDED,
                "detail": f"trailing {int(window)}-trade expectancy {out['trailing_expectancy']} < backtest CI low "
                          f"{ci_low}"}
    return {**out, "status": ACTIVE,
            "detail": f"trailing {int(window)}-trade expectancy {out['trailing_expectancy']} >= backtest CI low {ci_low}"}


def _pair_key(row: dict) -> tuple:
    """One entry: symbol, family, side, session and entry time. T-4124: not the bar interval, since the MODELLED layer
    has one bar basis (5-minute) and REAL_OPTION its 1-minute premiums; a signal is the same entry on either."""
    return (row.get("symbol"), row.get("family"), row.get("side"), row.get("session"), row.get("entry_at"))


def model_error(trades: Iterable[dict]) -> dict[str, Any]:
    """MODELLED versus REAL_OPTION on the same entries. Error = modelled net minus real net (rupees, 1 lot after
    costs). Entries present in only one layer are counted, never paired. ``None`` statistics when nothing pairs."""
    modelled: dict[tuple, dict] = {}
    real: dict[tuple, dict] = {}
    for row in trades:
        if row.get("net_rupees") is None:
            continue
        if row.get("layer") == "MODELLED":
            modelled.setdefault(_pair_key(row), row)
        elif row.get("layer") == "REAL_OPTION":
            real.setdefault(_pair_key(row), row)
    keys = sorted(set(modelled) & set(real), key=lambda k: tuple(str(x) for x in k))
    pairs = []
    for k in keys:
        m, r = modelled[k], real[k]
        pairs.append({"symbol": k[0], "family": k[1], "side": k[2], "session": k[3], "entry_at": k[4],
                      "interval": m.get("interval"), "modelled_net": float(m["net_rupees"]), "real_net": float(r["net_rupees"]),
                      "error": round(float(m["net_rupees"]) - float(r["net_rupees"]), 2),
                      "same_outcome": m.get("outcome") == r.get("outcome"),
                      "same_strike": m.get("strike") == r.get("strike")})
    errors = [p["error"] for p in pairs]
    return {"label": "MODELLED vs REAL_OPTION on the same entries (modelled net - real net, 1 lot after costs)",
            "pairs": len(pairs), "modelled_only": len(set(modelled) - set(real)),
            "real_only": len(set(real) - set(modelled)),
            "mean_error": round(fmean(errors), 2) if errors else None,
            "mean_abs_error": round(fmean(abs(e) for e in errors), 2) if errors else None,
            "outcome_agreement": round(sum(p["same_outcome"] for p in pairs) / len(pairs), 4) if pairs else None,
            "detail": pairs}

"""T-2432 (owner 30 Oct): the Backtest page's "closest to certified" list. Read-only and pure over what the
certification already wrote: ``backtest/gate_report.json`` (backtest/core/certify.py: ``certification.cells``,
each candidate cell with its status, development / holdout statistics and the reasons it missed). There is NO verdict
rule here: a check fails exactly when certify.py listed it as a reason, and every threshold shown (trades, sessions,
session-level t, FDR q, holdout trades, the money limits) is read from the same config the certification uses
(risk.yaml backtest_gate, validation.yaml), never copied.

"Distance" = the failing checks and the shortfall of each. Ranked by the number of failing checks, then by the summed
relative shortfall (|limit - value| / max(|limit|, 1)); a check whose figure cannot be measured counts as a full 1.
Cells that cannot be certified at all (unproven family, ineligible market type, modelled evidence) and cells already
CERTIFIED are not listed. The list is research evidence on modelled / replay trades (PAPER-SIMULATED), never a
recommendation, approval or order.
"""
from __future__ import annotations

from typing import Any, Callable

LISTED = ("DEVELOPMENT_FAIL", "PENDING_HOLDOUT_SAMPLE", "FAILED", "REFUSED_SPENT_HOLDOUT", "REFUSED_REPEAT")

# check id -> (plain label, kind of figure); kind drives the page's formatting only
LABELS = {"trades": ("Trades", "count"), "sessions": ("Trading days", "count"),
          "t_stat": ("Day-by-day t-score", "number"), "fdr": ("Not a lucky pick (false-discovery test)", "p"),
          "holdout_trades": ("Holdout trades", "count"), "t1_rate": ("First-target hit rate", "share"),
          "regime": ("Market-type check", "text"), "other": ("Other check", "text"),
          "holdout_spent": ("Holdout days", "text")}
MONEY = {"expectancy": ("Average trade after costs", "rupees"),
         "ci_low": ("Low end of the likely range", "rupees"),
         "stressed_expectancy": ("Average trade when costs are higher", "rupees"),
         "max_dd_r": ("Worst losing streak (in R)", "number"),
         "wf_positive_share": ("Share of test periods that made money", "share")}


def _check(rules: Any, cid: str, have, need, detail: str | None = None) -> dict:
    have, need = rules.finite(have), rules.finite(need)
    label, kind = MONEY.get(cid) or LABELS[cid]
    if have is None or need is None:
        short, rel = None, 1.0
    else:
        short = round(abs(need - have), 4)
        rel = short / max(abs(need), 1.0)
    return {"id": cid, "label": label, "kind": kind, "have": have, "need": need, "short": short,
            "relative": round(rel, 4), "detail": detail}


def _checks(rules: Any, reasons: list[str], stats: dict, gate: dict, trades_min: int, fdr_q) -> list[dict]:
    """The failing checks of ``reasons`` (certify.py's "CODE: detail" lines) measured against ``stats``."""
    by_code = {code: (key, limit_key) for key, limit_key, code, _ in rules.THRESHOLDS}
    out = []
    for line in reasons:
        code, _, detail = str(line).partition(":")
        code = code.strip()
        if code == "INSUFFICIENT_TRADES":
            out.append(_check(rules, "trades", stats.get("n") or 0, trades_min))
        elif code == "INSUFFICIENT_SESSIONS":
            out.append(_check(rules, "sessions", stats.get("sessions"), gate.get("min_sessions")))
        elif code == "T_STAT_BELOW_MIN":
            out.append(_check(rules, "t_stat", stats.get("t_stat"), gate.get("min_t_stat")))
        elif code == "FDR":
            out.append(_check(rules, "fdr", stats.get("p_value"), fdr_q, detail.strip()))
        elif code == "T1_RATE_BELOW_MIN":
            floor = gate.get("min_t1_rate")
            out.append(_check(rules, "t1_rate", stats.get("t1_rate"),
                              stats.get("break_even_t1_rate") if floor == "break_even" else floor))
        elif code in by_code:
            key, limit_key = by_code[code]
            out.append(_check(rules, key, stats.get(key), gate.get(limit_key)))
        elif code == "REGIME_NEGATIVE":
            out.append(_check(rules, "regime", None, None, detail.strip()))
        else:
            out.append(_check(rules, "other", None, None, str(line)))
    return out


def _cell_row(rules: Any, cell: dict, gate: dict, validation: dict,
              bound: Callable[[str | None], dict | None] | None = None) -> dict | None:
    status = cell.get("status")
    if status not in LISTED:
        return None
    holdout_min = (validation.get("minimum_sample") or {}).get("holdout_trades")
    q = (validation.get("backtest_gate") or {}).get("fdr_q")
    trades_min = int(gate.get("min_trades") or 0)
    dev, hold = cell.get("development") or {}, cell.get("holdout") or {}
    reasons = list(cell.get("reasons") or [])
    if status == "DEVELOPMENT_FAIL":
        checks, stage = _checks(rules, reasons, dev, gate, trades_min, q), "development"
    elif status == "FAILED":
        checks, stage = _checks(rules, reasons, hold, gate, holdout_min, q), "holdout"
    elif status == "PENDING_HOLDOUT_SAMPLE":
        checks, stage = [_check(rules, "holdout_trades", cell.get("holdout_trades") or 0, holdout_min)], "holdout"
    elif status == "REFUSED_SPENT_HOLDOUT":
        checks = [_check(rules, "holdout_spent", None, None, "every holdout day of this cell is already used; new days are needed")]
        stage = "holdout"
    else:     # REFUSED_REPEAT: its holdout was judged once already
        if cell.get("recorded") == "CERTIFIED":
            return None
        checks = [_check(rules, "other", None, None, f"holdout already judged: {cell.get('recorded') or 'unknown'}")]
        stage = "holdout"
    return {"family": cell.get("family"), "side": cell.get("side"), "evidence": rules.layer_type(cell.get("layer")),
            "layer": cell.get("layer"), "status": status, "stage": stage, "failing": len(checks),
            "shortfall": round(sum(c["relative"] for c in checks), 4), "checks": checks,
            # T-2997: a MODELLED cell's figures are an upper bound of the recorded prices (never listed as a pass)
            "upper_bound": bound(cell.get("layer")) if bound else None}


# T-2432 follow-up (live 1 Nov: the card said "None waiting on tests" while every candidate cell of the report was an
# unproven family): why the cells that are not listed are left out, in plain words, counted from certify.py's statuses
LEFT_OUT = {"UNPROVEN_FAMILY": "idea type not yet backed by published research",
            "REGIME_INELIGIBLE": "no trades in a market type the idea type may trade",
            "MODELLED_SCREEN_ONLY": "modelled prices only, an upper bound (certification needs real option prices)",
            "CERTIFIED": "already passed every test",
            "REFUSED_REPEAT": "already passed every test"}


def _left_out(cells: list[dict], listed: int) -> tuple[dict, str | None]:
    counts: dict[str, int] = {}
    for cell in cells:
        status = str(cell.get("status") or "UNKNOWN")
        if status not in LISTED or (status == "REFUSED_REPEAT" and cell.get("recorded") == "CERTIFIED"):
            counts[status] = counts.get(status, 0) + 1
    if listed or not counts:
        return counts, None
    parts = [f"{n} {LEFT_OUT.get(s, s.replace('_', ' ').lower())}" for s, n in sorted(counts.items(), key=lambda kv: -kv[1])]
    return counts, f"none of the {len(cells)} candidate cells can be certified now: " + "; ".join(parts)


def run_figures(cert: dict) -> dict:
    """T-2870 / T-2871 (live 5 Nov: no holdout sessions, cumulative trials, DSR or PBO anywhere on the Backtest page):
    the last certification run's own figures, as certify.py wrote them (no figure computed here). ``dsr``: the
    development cells' Deflated Sharpe Ratios (report only, never a gate): how many were measured and the highest;
    ``pbo``: the probability of backtest overfitting (CSCV, report only) with its state and reason."""
    cells = cert.get("cells") or []
    measured = [d for d in (((c.get("development") or {}).get("deflated_sharpe") or {}) for c in cells)
                if d.get("state") == "OK" and isinstance(d.get("dsr"), (int, float))]
    best = max(measured, key=lambda d: d["dsr"]) if measured else None
    dsr_reasons = sorted({str(d.get("reason")) for d in (((c.get("development") or {}).get("deflated_sharpe") or {})
                                                            for c in cells) if d.get("state") != "OK" and d.get("reason")})
    pbo = cert.get("pbo") or {}
    return {"trials": cert.get("trials"), "run_trials": cert.get("run_trials"), "fdr_trials": cert.get("fdr_trials"),
            "holdout": cert.get("holdout"), "development": cert.get("development"), "embargo": cert.get("embargo"),
            "dsr": {"measured": len(measured), "cells": len(cells), "best": best["dsr"] if best else None,
                    "reason": None if measured else (dsr_reasons[0] if dsr_reasons else "no development cell measured")},
            "pbo": {"state": pbo.get("state") or "UNAVAILABLE", "pbo": pbo.get("pbo"), "splits": pbo.get("splits"),
                    "trials": pbo.get("trials"), "reason": pbo.get("reason")}}


def closest(report: dict | None, gate: dict, validation: dict, version: str | None = None, rules: Any = None,
            bound: Callable[[str | None], dict | None] | None = None) -> dict:
    """The ranked list from one gate_report.json body; states are stated, never guessed. ``rules`` is
    backtest.core.gate_rules (the caller, backtest_summary, owns that import: one reader of the gate's rules).
    T-2997: ``bound`` (backtest.model_bound.upper_bound, passed by the same caller) labels a MODELLED cell's row, and
    ``modelled_upper_bound`` says in words what the left-out modelled cells' figures are worth."""
    cert = (report or {}).get("certification") or {}
    if not report or not cert.get("cells"):
        why = (cert.get("reason") if cert.get("status") == "SKIPPED" else None) or "no certification run has been recorded yet"
        return {"state": "UNAVAILABLE", "reason": why, "cells": []}
    rows = [r for r in (_cell_row(rules, c, gate, validation, bound) for c in cert["cells"]) if r]
    rows.sort(key=lambda r: (r["failing"], r["shortfall"], str(r["family"]), str(r["side"])))
    for rank, row in enumerate(rows, 1):
        row["rank"] = rank
    minimum = validation.get("minimum_sample") or {}
    left_out, why_empty = _left_out(cert["cells"], len(rows))
    modelled = [c for c in cert["cells"] if c.get("status") == "MODELLED_SCREEN_ONLY"]
    label = bound(modelled[0].get("layer")) if bound and modelled else None
    return {"state": "OK" if rows else "EMPTY", "reason": why_empty, "left_out": left_out,
            "modelled_upper_bound": (label or {}).get("text"),
            "report_version": report.get("config_version"),
            "current": version is None or report.get("config_version") == version,
            "generated_at": report.get("generated_at"), "holdout": cert.get("holdout"), "run": run_figures(cert),
            "thresholds": {"trades": gate.get("min_trades"), "sessions": gate.get("min_sessions"),
                           "t_stat": gate.get("min_t_stat"),
                           "fdr_q": (validation.get("backtest_gate") or {}).get("fdr_q"),
                           "holdout_trades": minimum.get("holdout_trades")},
            "cells": rows,
            "basis": "Research on modelled replay trades (PAPER-SIMULATED): what each idea still misses for certification, "
                     "from the last certification run. Nothing here approves a trade."}

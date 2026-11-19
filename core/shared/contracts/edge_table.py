"""The edge table: one file, the contract between its writer and its readers (owner 19 Nov 2026: "model them and refine so the system can
provide the details of the edge %").

The jobs step ``edge_table`` (``backtest.research.edge_model``, after the night's backtest run) measures, for every family, market cell and live
setup the backtest or the paper ledger holds, a pre-registered edge estimate and writes ONE file under the backtest data root. The ideas service
reads it (``ideas.edge_table_router``) and never runs backtest code (T-3377); the Ideas card and the alert message read the same row through
:func:`lookup` and print :func:`sentence`.

What a row says: the expected net R per trade after costs with a 95 % session-block bootstrap range, the win %, the break-even win %, the cost drag,
the number of trades and of independent sessions, the deflated Sharpe ratio against the research programme's trials, and a plain grade. The
grade is a RESEARCH grade measured on the stored sample: it never replaces the forward-record rule of D-014, never gates, sizes or blocks an
alert (D-013), and ``p_edge_positive`` is a measured bootstrap share on that sample, never a promise.

The reader fails closed: a missing, unreadable or other-schema file reads "no record", never a grade. Pure: names, text and lookups, no I/O except
:func:`read`.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

SCHEMA = 1
FILE = "backtest/edge_table.json"   # under the backtest data root (MIA_BACKTEST_DATA_DIR in every container)
PROVEN, SMALL_EDGE, NO_EDGE, NOT_TESTED = "PROVEN", "small edge", "no edge", "not tested"
GRADES = (PROVEN, SMALL_EDGE, NO_EDGE, NOT_TESTED)
LEVELS = ("family", "market_cell", "paper_family", "library_rule")
LABEL = ("Measured on the stored backtest and the paper ledger: a research grade, UNCALIBRATED, never a promise, never a gate, a size or an alert "
         "(D-013); it does not replace the forward-record PROVEN rule (D-014)")
NO_RECORD = "No backtest record for this setup yet."


def path(root: Path | str) -> Path:
    return Path(root) / FILE


def read(root: Path | str) -> tuple[dict | None, str | None]:
    """(table, None), or (None, why). A missing, half-written or other-schema file is never a table."""
    p = path(root)
    try:
        table = json.loads(p.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None, "the edge table has not been built yet"
    except (OSError, ValueError):
        return None, "the edge table file could not be read"
    if not isinstance(table, dict) or table.get("schema") != SCHEMA or not isinstance(table.get("rows"), list):
        return None, "the edge table is of another schema"
    return table, None


def _num(v: Any) -> float | None:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and v == v else None


def sentence(row: dict | None) -> str:
    """The one plain sentence of a row, for the Ideas card and the alert message. Always names n; a row that is not tested says so."""
    if not row:
        return NO_RECORD
    n, grade = int(row.get("n") or 0), row.get("grade")
    unit = row.get("unit_short") or "of the risk"
    mean, lo, hi, win = _num(row.get("edge_pct")), _num(row.get("edge_pct_low")), _num(row.get("edge_pct_high")), _num(row.get("win_pct"))
    d = int(row.get("decimals") or 1)
    if grade == NOT_TESTED or mean is None:
        early = f" The first {n} trades read {mean:+.{d}f} % {unit} per trade." if mean is not None and n >= 20 else ""
        return f"Our record for this setup: only {n} trades, too few to grade. Not tested.{early}"
    rng = f" (95 % range {lo:+.{d}f} to {hi:+.{d}f})" if lo is not None and hi is not None else ""
    wins = f", win {win:.0f} %" if win is not None else ""
    why = f" {row['grade_detail'][0].upper()}{row['grade_detail'][1:]}." if grade == NO_EDGE and lo is not None and lo > 0 and row.get("grade_detail") else ""   # a positive range that is not an edge says why
    unproven = " (not proven)" if grade == SMALL_EDGE else ""
    return f"Our record for this setup: {n} trades{wins}, edge {mean:+.{d}f} % {unit} per trade{rng}. Grade: {grade}{unproven}.{why} Measured on past data, not a promise."


def lookup(table: dict | None, family: str, side: str | None = None, layer: str | None = None, regime_key: str | None = None) -> dict | None:
    """The most specific row for a setup: its market cell when that cell was measured, else the family row of the layer (the first layer holding
    one when ``layer`` is None, in the order the table lists them), else the paper-ledger row, else the library rule. None = no record."""
    if not table:
        return None
    rows = [r for r in table.get("rows", []) if r.get("family") == family and (side is None or r.get("side") in (side, "ALL"))]
    if not rows:
        return None
    if layer:
        rows = [r for r in rows if r.get("layer") == layer] or rows
    if regime_key:
        cell = [r for r in rows if r.get("level") == "market_cell" and r.get("regime_key") == regime_key and r.get("grade") != NOT_TESTED]
        if cell:
            return cell[0]
    for level in ("family", "paper_family", "library_rule", "market_cell"):
        got = [r for r in rows if r.get("level") == level]
        if got:
            return got[0]
    return None

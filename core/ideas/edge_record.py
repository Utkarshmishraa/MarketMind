"""The edge record of one setup, for the Ideas card and the alert message (owner 19 Nov 2026: "model them and refine so it can provide
details of the edge %"). READ ONLY.

ONE cached read of the edge table (``backtest/edge_table.json``, written by the nightly ``edge_table`` job, contract
``shared.contracts.edge_table``): the file is re-read only when it moved (modified time and size), never once per card. A missing,
half-written or other-schema file reads "no record", never a grade. The words are the table's own (``edge_table.sentence``); the grade
is a RESEARCH grade on stored results, UNCALIBRATED, and gates, sizes and blocks nothing (D-013).
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Callable

from shared.contracts import edge_table as et

_kept: dict = {}   # file path -> ((mtime_ns, size), table): the table is re-read only when the file moved


def data_root() -> Path | None:
    value = os.getenv("MM_BACKTEST_DATA_DIR", "").strip() or os.getenv("MIA_BACKTEST_DATA_DIR", "").strip()
    return Path(value) if value else None


def load(root: Path | None) -> tuple[dict | None, str | None]:
    if root is None:
        return None, "no backtest data root is configured"
    path = et.path(root)
    try:
        st = path.stat()
    except OSError:
        return et.read(root)   # the reader names why (missing / unreadable)
    stamp = (st.st_mtime_ns, st.st_size)
    held = _kept.get(str(path))
    if held and held[0] == stamp:
        return held[1], None
    table, why = et.read(root)
    if table is not None:
        _kept[str(path)] = (stamp, table)
    return table, why


def table() -> dict | None:
    """The cached table, None when there is none (no record)."""
    return load(data_root())[0]


def _sides(item: dict) -> list[str]:
    """The table's side names that can hold this idea's record: the bought option's type (CE / PE), then the paper ledger's BUY / SELL."""
    pay = item.get("payload") if isinstance(item.get("payload"), dict) else {}
    contract = pay.get("contract") if isinstance(pay.get("contract"), dict) else {}
    out = [str(contract.get("option_type") or "").upper(), str(pay.get("side") or item.get("side") or "").upper()]
    if contract.get("option_type") and "BUY" not in out:
        out.append("BUY")   # an option idea without a side is a bought option (desk_action._direction_of)
    return [s for s in dict.fromkeys(out) if s in ("CE", "PE", "BUY", "SELL")]


def row_for(item: dict | None, get_table: Callable[[], dict | None] | None = None) -> dict | None:
    """The table row of an idea (its family and side), None = no record. Never a guess: an idea without a family or side has none."""
    from ideas.ideas.priority_list import family_of
    family = family_of(item)
    if not family or not isinstance(item, dict):
        return None
    got = (get_table or table)()
    for side in _sides(item):
        row = et.lookup(got, str(family), side)
        if row:
            return row
    return None


def for_card(item: dict | None, get_table: Callable[[], dict | None] | None = None) -> dict:
    """The Ideas card's block: {state: OK | NO_RECORD, text, grade, n, label}. The text is the table's one sentence."""
    row = row_for(item, get_table)
    if row is None:
        return {"state": "NO_RECORD", "text": et.NO_RECORD, "grade": None, "n": 0, "label": et.LABEL}
    return {"state": "OK", "text": et.sentence(row), "grade": row.get("grade"), "n": int(row.get("n") or 0), "label": et.LABEL}


def for_alert(item: dict | None, get_table: Callable[[], dict | None] | None = None) -> dict | None:
    """The alert's two facts {grade, n}; None without a record (the line is then left out, the card says "no record")."""
    row = row_for(item, get_table)
    if row is None or row.get("grade") not in et.GRADES:
        return None
    return {"grade": row["grade"], "n": int(row.get("n") or 0)}

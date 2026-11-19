"""The edge table read (owner 19 Nov 2026): the pre-registered edge estimate of every family, market cell and live setup, for the Ideas card and the
alert message. READ ONLY.

GET /api/ideas/edge-table                        the table's header (label, design, grade counts) and the family and paper-family rows;
                                                 ``?level=market_cell|library_rule|family|paper_family`` and ``?family=`` ``?grade=`` narrow it
GET /api/ideas/edge-table/lookup?family=&side=   the most specific row for one setup (its market cell when ``regime_key`` is given and measured,
                                                 else the family row, else the paper-ledger or library row) and its one plain sentence

The file is written by the jobs step ``edge_table`` (``backtest.research.edge_model``) under the backtest data root; this service never runs backtest
code (T-3377) and never writes. A missing or unreadable file is an honest "no record" answer, never a grade. The grade is a RESEARCH grade measured on
stored results (``shared.contracts.edge_table.LABEL``): it gates, sizes and blocks nothing (D-013).
"""
from __future__ import annotations

import logging
import os
from pathlib import Path

from fastapi import APIRouter, Query

from shared.contracts import edge_table as et

_log = logging.getLogger(__name__)
DEFAULT_LEVELS = ("family", "paper_family")
_kept: dict = {}   # file path -> ((mtime_ns, size), table): the table is re-read only when the file moved


def data_root() -> Path | None:
    value = os.getenv("MIA_BACKTEST_DATA_DIR", "").strip()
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


def build_router() -> APIRouter:
    router = APIRouter()

    def table_or_say() -> dict | None:
        table, why = load(data_root())
        if table is None:
            _log.info("edge_table_unavailable reason=%s", why)
        return table

    @router.get("/api/ideas/edge-table")
    def edge_table(level: str | None = Query(None, pattern=r"^(family|market_cell|paper_family|library_rule)$"),
                   family: str | None = Query(None, max_length=80), grade: str | None = Query(None, max_length=20)):
        table = table_or_say()
        if table is None:
            return {"state": "NO_RECORD", "reason": load(data_root())[1], "label": et.LABEL, "rows": []}
        rows = [r for r in table["rows"] if (r.get("level") in ((level,) if level else DEFAULT_LEVELS))
                and (not family or r.get("family") == family) and (not grade or r.get("grade") == grade)]
        return {"state": "OK", "schema": table["schema"], "generated_at": table.get("generated_at"), "label": table.get("label", et.LABEL),
                "design": table.get("design"), "grade_rules": table.get("grade_rules"), "built_from": table.get("built_from"),
                "grade_counts": table.get("grade_counts"), "levels": list(et.LEVELS), "rows": rows}

    @router.get("/api/ideas/edge-table/lookup")
    def lookup(family: str = Query(..., min_length=1, max_length=80), side: str | None = Query(None, max_length=8),
               layer: str | None = Query(None, max_length=20), regime_key: str | None = Query(None, max_length=80)):
        table = table_or_say()
        if table is None:
            return {"state": "NO_RECORD", "row": None, "sentence": et.NO_RECORD, "label": et.LABEL}
        row = et.lookup(table, family, side, layer, regime_key)
        return {"state": "OK" if row else "NO_RECORD", "row": row, "sentence": et.sentence(row), "label": et.LABEL,
                "generated_at": table.get("generated_at")}

    return router

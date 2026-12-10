"""T-2590 (owner 1 Nov 2026): the manual-holdings import is deleted end to end; Kite holdings show by themselves.

No code may reach the retired paths again: the server's /zerodha/holdings/manual (GET/PUT) and /zerodha/holdings/import
(POST), the store behind them and the web functions that called them. Fails on the old code (the broker controller and
store, lib/api-client.js, hooks/usePortfolio.ts, the System accounts view and the e2e fixtures all named them).
"""
from __future__ import annotations

import os
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCANNED = ("core", "ai", "scripts", "deploy")
SKIP_DIRS = {"node_modules", ".next", "__pycache__", ".venv", ".pytest_cache", "test-results", "playwright-report", ".docker-context"}
SUFFIXES = {".py", ".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".json", ".sh", ".ps1", ".yaml", ".yml", ".sql"}
RETIRED = re.compile(r"holdings/manual|zerodha/holdings/import|manual_holdings_store|manual_holdings_controller"
                     r"|importHoldingsManual|getManualHoldings|replaceManualHoldings")
# this ticket's own tests name the retired paths to prove they are gone
ALLOWED = {"core/broker/tests/test_retired_reads_and_tables.py"}


def code_files():
    for top in SCANNED:
        for folder, dirs, files in os.walk(ROOT / top):
            dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
            for name in files:
                path = Path(folder) / name
                if path.suffix in SUFFIXES:
                    yield path


def test_no_code_reaches_the_retired_manual_holdings_paths():
    hits = []
    for path in code_files():
        rel = path.relative_to(ROOT).as_posix()
        if rel in ALLOWED:
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        hits += [f"{rel}: {m.group(0)}" for m in RETIRED.finditer(text)]
    assert hits == []


def test_the_scan_finds_a_retired_path():
    assert RETIRED.search("tracedFetch(`/api/broker/zerodha/holdings/manual${path}`")
    assert RETIRED.search("from src.services import manual_holdings_store as store")
    assert not RETIRED.search("/api/broker/zerodha/holdings?portfolio=utkarsh")

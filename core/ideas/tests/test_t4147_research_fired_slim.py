"""T-4147 (19 Nov 2026 triage): the Charts rail downloaded the whole 4.9 MB research-loop answer for one list.
GET /api/ideas/research-loop?only=fired carries the ``research_rules`` block cut to its state, session and fired signals; the
rules' tiers, lines and market cells (the bulk) are left out. Fails on the old code: no such route and no ``fired_view``.
A stand-in rule library; no network, no files."""
from __future__ import annotations

import asyncio
import json

import pytest
from fastapi import HTTPException

from ideas import research_loop
from ideas.research_loop_router import build_router

FIRED = [{"rule": "BULL_FLAG", "title": "Bull and bear flags", "symbol": "TCS", "side": "long", "level": 4120.5, "tier": "SMALL EDGE"}]
LIBRARY = {"state": "OK", "label": "RESEARCH", "status": "RESEARCH", "session": "2026-11-18", "fired": FIRED,
           "rules": [{"name": f"R{i}", "tiers": {"a": {"n": i}}, "lines": {"a": {"years": []}}} for i in range(2000)],
           "market_cells": [{"cell": i} for i in range(500)], "controls": [1], "coverage": {"x": 1}}


class _Ledger:
    database_path = "ledger.sqlite3"


def _route():
    """The one research-loop route asked with ``only=fired`` (no new route declaration: the route inventory is unchanged)."""
    router = build_router(None, "trading.sqlite3", ledger=_Ledger())
    view = {r.path: r.endpoint for r in router.routes if "GET" in r.methods}["/api/ideas/research-loop"]
    return lambda: view(only="fired")


def test_the_slim_read_keeps_state_session_and_the_fired_signals_only(monkeypatch):
    monkeypatch.setattr(research_loop, "_research_rules", lambda: LIBRARY)
    slim = asyncio.run(_route()())
    assert slim == {"research_rules": {"state": "OK", "label": "RESEARCH", "status": "RESEARCH", "session": "2026-11-18",
                                       "fired": FIRED}}
    assert len(json.dumps(slim)) * 50 < len(json.dumps({"research_rules": LIBRARY})), "old: the whole library was sent"


def test_an_unreadable_library_says_unavailable_with_its_reason_and_a_failing_build_is_a_503(monkeypatch):
    monkeypatch.setattr(research_loop, "_research_rules", lambda: {"state": "UNAVAILABLE", "reason": "the research rules have not run yet"})
    assert asyncio.run(_route()()) == {"research_rules": {"state": "UNAVAILABLE", "reason": "the research rules have not run yet"}}

    def broken():
        raise OSError("disk")
    monkeypatch.setattr(research_loop, "fired_view", broken)
    with pytest.raises(HTTPException) as refused:
        asyncio.run(_route()())
    assert refused.value.status_code == 503

"""T-2520: ONE reader of the quote stale limit (ideas.yaml monitoring.quote_stale_seconds; settings registry
alerts.quote_stale): ideas.ideas.params.quote_stale_seconds. The board's data chip (ops_board), the Desk watch's quote
check (desk_watch_router, which fell back to 120 s in silence), the config facts the pages read (config_context) and the
monitor all use it, and a missing or invalid value fails closed with its reason. SIMULATED configs; fixed clock."""
from __future__ import annotations

import asyncio
import inspect
import json
import shutil
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest
import yaml

from ideas import config_context as cc, desk_watch as dw, ops_board
from ideas.ideas import monitor
from ideas.ideas import params as idea_params
from ideas.ideas.params import quote_stale_seconds
from ideas.tests.test_desk_watch import GOOD_CONTRACT, GOOD_QUOTE, NOW as DESK_NOW
from ideas.operations import Operations
from ideas.storage import Repository
from ideas.tests.test_t1216_ops_board import STATUS, ai_down, summary_with

CONFIG = Path(cc.__file__).resolve().parents[1] / "config"
NOW = datetime(2026, 10, 30, 5, 0, tzinfo=timezone.utc)          # Fri 30 Oct 10:30 IST, the market trades


def test_the_one_reader_returns_the_configured_limit():
    ideas = yaml.safe_load((CONFIG / "ideas.yaml").read_text(encoding="utf-8"))
    assert quote_stale_seconds() == ideas["monitoring"]["quote_stale_seconds"]
    assert quote_stale_seconds({"monitoring": {"quote_stale_seconds": 90}}) == 90


@pytest.mark.parametrize("params", [{}, {"monitoring": {}}, {"monitoring": None}, {"monitoring": {"quote_stale_seconds": 0}},
                                    {"monitoring": {"quote_stale_seconds": True}},
                                    {"monitoring": {"quote_stale_seconds": "120"}}])
def test_missing_or_invalid_fails_with_the_reason(params):
    with pytest.raises(ValueError, match="monitoring.quote_stale_seconds must be a number > 0"):
        quote_stale_seconds(params)


def test_desk_quote_check_fails_closed_without_a_limit():
    t = dw.truth_checks(contract=GOOD_CONTRACT, listed={"state": "VALID", "reason": "listed"},
                        today=date(2026, 10, 9), min_days=2, quote=GOOD_QUOTE, quote_stale_seconds=None,
                        spot_age_seconds=4, spot_limit_seconds=60, now=DESK_NOW, quote_stale_error="not set")
    fresh = next(c for c in t["checks"] if c["name"] == "QUOTE_FRESH")
    assert not t["verified"] and fresh["status"] == "FAIL"     # old code: TypeError (and the router used 120 s)
    assert fresh["detail"] == "quote stale limit not read (not set)"


def test_desk_watch_router_has_no_silent_default():
    from ideas import desk_watch_router
    src = inspect.getsource(desk_watch_router)
    assert "quote_stale_seconds(params)" in src
    assert "or 120" not in src and "quote_stale = 120" not in src      # old: a silent 120 s fallback


def test_config_context_names_a_missing_limit(tmp_path):
    folder = tmp_path / "config"
    shutil.copytree(CONFIG, folder)
    path = folder / "ideas.yaml"
    path.write_text(path.read_text(encoding="utf-8").replace("  quote_stale_seconds: 120", "  quote_stale_after: 120"),
                    encoding="utf-8")
    body = cc.build_context(config_dir=folder, today=date(2026, 10, 23), loaded_at="t")
    assert body["staleSeconds"] is None
    assert any("monitoring.quote_stale_seconds must be a number > 0" in p for p in body["problems"])   # old: no problem


def test_the_monitor_refuses_a_missing_limit():
    params = idea_params.load_params()
    params["monitoring"] = {k: v for k, v in params["monitoring"].items() if k != "quote_stale_seconds"}
    with pytest.raises(monitor.MonitoringConfigError, match="quote_stale_seconds"):
        monitor.load_monitoring(params)


@pytest.fixture
def up_store(tmp_path):
    ops = Operations(Repository(tmp_path / "ops.db"), {})
    report = {"captured_at": (NOW - timedelta(seconds=30)).isoformat(), "services": [
        {"service": name, "status": "UP"} for name in ("ORCHESTRATOR", "SIGNAL_ENGINE", "INSIGHT", "SERVER", "TRACKER",
                                                       "CLIENT")]}
    with ops.store.connect() as conn:
        conn.execute("INSERT INTO operational_reports VALUES (?,?)", (report["captured_at"], json.dumps(report)))
    return ops.store


def test_the_board_uses_the_one_reader_and_says_when_it_is_unread(up_store, monkeypatch):
    assert not hasattr(ops_board, "quote_stale_seconds")                 # old: the board's own copy
    monkeypatch.setattr(idea_params, "load_params", lambda: {"monitoring": {}})
    status = {**STATUS, "market_open": True}

    async def status_get():
        return status

    async def collection():
        return {"computed_at": NOW.isoformat(), "ticks": {"state": "live", "last_tick_age_s": 1.0}, "datasets": []}
    board = ops_board.OpsBoard(status_get=status_get, summary=summary_with({}), store=up_store,
                               aiad_cfg=lambda: ("http://ai:8766", "tok"), http_get=ai_down, ttl=10.0,
                               monotonic=lambda: 0.0, now=lambda: NOW, jobs=lambda now: {"health": "OK"},
                               rest=lambda now: {"collector": False}, collection=collection,
                               restart=lambda now: None)
    data = asyncio.run(board.get())["header"]["data"]
    assert data["budget_seconds"] is None and data["capture"] == "GAP"     # old: OK (prices never judged stale)
    assert data["capture_reason"] == "quote stale limit not read (ValueError)"

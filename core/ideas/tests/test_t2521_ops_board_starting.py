"""T-2521: a service restarted by a deploy or the morning start reads as STARTING on the operations board, never down,
for the configured start window (config/logging.yaml operations.startup_grace_seconds); still not answering after it
is down.

Live 31 Oct (after the cd68eab9f deploy): Broker, Trades, Web and Market data read FAULT for about 6 minutes while Docker
had them healthy. Root cause: a card's health was the newest 60 s probe report's verdict with no notion of a restart;
the probes taken while the deploy recreated those containers (or before trades and web had started: they wait for ideas
to be healthy) said UNAVAILABLE, and the new ideas process's first probe also waited for the 24 h slow-list read
(Operations.warm_slow), so the report taken before the restart stayed the newest. SIMULATED probe reports, a fixed
clock, injected restart signals; no network, no Docker."""
from __future__ import annotations

import asyncio
import json
import os
import threading
from datetime import datetime, timedelta, timezone

import pytest

from ideas import header_facts as hf, ops_board
from ideas.operations import Operations
from ideas.storage import Repository
from ideas.tests.test_t1216_ops_board import STATUS, ai_down, summary_with

NOW = datetime(2026, 10, 31, 7, 16, tzinfo=timezone.utc)          # Sat 31 Oct 12:46 IST, six minutes after the deploy
DEPLOY = NOW - timedelta(minutes=5)                                 # 12:41 IST
GRACE = 300.0
RESTARTED = ("SERVER", "TRACKER", "CLIENT", "INSIGHT")              # broker, trades, web, market-data


@pytest.fixture
def store(tmp_path):
    ops = Operations(Repository(tmp_path / "ops.db"), {})
    report = {"captured_at": (NOW - timedelta(seconds=30)).isoformat(), "interval_seconds": 60, "services": [
        {"service": "ORCHESTRATOR", "status": "UP", "runtime": {"pid": 7}},
        {"service": "SIGNAL_ENGINE", "status": "UP"},
        *({"service": name, "status": "UNAVAILABLE", "error_type": "ConnectError"} for name in RESTARTED)]}
    with ops.store.connect() as conn:
        conn.execute("INSERT INTO operational_reports VALUES (?,?)", (report["captured_at"], json.dumps(report)))
    return ops.store


def board(store, *, signal_at=DEPLOY, grace=lambda: GRACE, status=STATUS):
    async def status_get():
        return status
    return ops_board.OpsBoard(
        status_get=status_get, summary=summary_with({}), store=store, aiad_cfg=lambda: ("http://ai:8766", "tok"),
        http_get=ai_down, ttl=10.0, monotonic=lambda: 0.0, now=lambda: NOW, jobs=lambda now: {"health": "OK"},
        rest=lambda now: {"collector": False}, quote_stale=lambda: 120,
        restart=lambda now: {"at": signal_at, "why": "a deploy"} if signal_at else None, startup_grace=grace)


def cards(body):
    return {c["id"]: c for c in body["cards"]}


def services_item(body):
    return next(i for i in body["header"]["readiness"]["items"] if i["id"] == "services")


def test_services_not_answering_inside_the_start_window_read_starting_not_down(store):
    body = asyncio.run(board(store).get())
    by_id = cards(body)
    for cid in ("broker", "trades", "web", "market-data"):       # old code: FAULT for every one of them
        c = by_id[cid]
        assert c["health"] == "UNAVAILABLE" and c["starting"] is True, cid
        assert c["starting_since"] == DEPLOY.isoformat() and c["starting_until"] == (DEPLOY + timedelta(seconds=300)).isoformat()
        assert c["message"] == ("Starting after a restart at 12:41 IST (a deploy); shown as down if it still does not "
                                "answer by 12:46 IST")
    assert by_id["ideas"]["health"] == "OK" and "starting" not in by_id["ideas"]
    assert body["header"]["overall"] != "FAULT"
    assert not [c for c in body["header"]["causes"] if c["status"] == "FAULT"]
    item = services_item(body)
    assert item["level"] == "watch" and item["words"] == "Starting after a restart: Market data, Broker, Trades, Web"
    assert body["thresholds"]["startup_grace_seconds"] == GRACE


def test_a_service_still_not_answering_after_the_window_is_down(store):
    body = asyncio.run(board(store, signal_at=NOW - timedelta(seconds=GRACE + 1)).get())
    by_id = cards(body)
    assert all(by_id[c]["health"] == "FAULT" and "starting" not in by_id[c] for c in ("broker", "trades", "web"))
    assert body["header"]["overall"] == "FAULT"
    item = services_item(body)
    assert item["level"] == "act" and item["words"].startswith("Down: Market data, Broker, Trades, Web")


def test_no_restart_signal_means_down(store):
    body = asyncio.run(board(store, signal_at=None).get())
    assert cards(body)["broker"]["health"] == "FAULT" and services_item(body)["level"] == "act"


def test_an_unreadable_window_hides_nothing_and_says_why(store):
    def missing():
        raise KeyError("startup_grace_seconds")
    body = asyncio.run(board(store, grace=missing).get())
    assert cards(body)["broker"]["health"] == "FAULT"
    assert body["thresholds"]["startup_grace_seconds"] is None
    assert "operations.startup_grace_seconds not readable (KeyError" in body["thresholds"]["startup_grace_error"]


def test_a_fault_from_another_source_is_not_hidden_by_the_window(store):
    status = json.loads(json.dumps(STATUS))
    status["sources"]["workers"] = {"status": "FAULT", "workers": []}          # a required ideas loop failed
    status["sources"]["data"]["status"] = "FAULT"                                # the market data source itself
    by_id = cards(asyncio.run(board(store, status=status).get()))
    assert by_id["ideas"]["health"] == "FAULT"
    assert by_id["market-data"]["health"] == "FAULT" and "starting" not in by_id["market-data"]
    assert by_id["broker"]["starting"] is True


# ── the restart signal ──────────────────────────────────────────────────────────────────────────────────────────────

def _mark(folder, name, at):
    path = folder / name
    path.write_text("deploy abc", encoding="utf-8")
    os.utime(path, (at.timestamp(), at.timestamp()))


def test_the_newest_signal_wins_the_process_start_or_a_deploy_mark(tmp_path):
    started = (NOW - timedelta(minutes=20)).isoformat()
    assert ops_board.restart_signal(NOW, state_dir=tmp_path, process_started=started) == {
        "at": NOW - timedelta(minutes=20), "why": "this service started"}
    _mark(tmp_path, "last-deploy", NOW - timedelta(minutes=2))
    assert ops_board.restart_signal(NOW, state_dir=tmp_path, process_started=started) == {
        "at": NOW - timedelta(minutes=2), "why": "a deploy"}
    _mark(tmp_path, "maintenance", NOW - timedelta(seconds=30))       # a deploy is recreating containers now
    assert ops_board.restart_signal(NOW, state_dir=tmp_path, process_started=started)["at"] == NOW - timedelta(seconds=30)


def test_a_signal_after_now_is_not_used(tmp_path):
    _mark(tmp_path, "last-deploy", NOW + timedelta(minutes=1))
    assert ops_board.restart_signal(NOW, state_dir=tmp_path, process_started=(NOW + timedelta(minutes=1)).isoformat()) is None


def test_the_window_is_bounded_by_the_configured_length():
    signal = {"at": DEPLOY, "why": "a deploy"}
    assert ops_board.start_window(signal, DEPLOY + timedelta(seconds=300), 300.0)["until"] == (DEPLOY + timedelta(seconds=300)).isoformat()
    assert ops_board.start_window(signal, DEPLOY + timedelta(seconds=301), 300.0) is None
    assert ops_board.start_window(None, NOW, 300.0) is None and ops_board.start_window(signal, NOW, None) is None


def test_the_window_length_comes_from_logging_yaml():
    from shared.observability import settings
    settings.reload()
    assert ops_board.startup_grace_seconds() == 300.0


# ── header facts ────────────────────────────────────────────────────────────────────────────────────────────────────

def test_a_starting_market_data_service_is_a_capture_gap_not_down():
    cards_ = [{"id": "collector", "label": "Collector", "health": "OK"},
              {"id": "market-data", "label": "Market data", "health": "UNAVAILABLE", "starting": True}]
    data = hf.data_freshness(cards=cards_, rest=None, collection={"ticks": {"last_tick_age_s": 1.0}},
                             collection_error=None, market_open=True, budget_seconds=120, now=NOW)
    assert data["capture"] == "GAP" and data["capture_reason"] == "Market data starting after a restart"   # old: DOWN
    assert hf.market_item(cards_[1], {"nifty_context_age_seconds": 20}, None, True)["level"] == "watch"


def test_down_and_starting_together_name_both():
    item = hf.services_item([{"id": "broker", "label": "Broker", "health": "FAULT"},
                             {"id": "web", "label": "Web", "health": "UNAVAILABLE", "starting": True}])
    assert item["level"] == "act" and item["words"] == "Down: Broker; starting: Web"


# ── the first probe of a new process does not wait for the slow-list read ─────────────────────────────────────────

def test_the_first_probe_runs_before_the_slow_list_warm_read_finishes(tmp_path, monkeypatch):
    ops = Operations(Repository(tmp_path / "ops.db"), {})
    release, warmed, probed = threading.Event(), [], []
    monkeypatch.setattr(ops, "start_legacy_migration", lambda: None)

    def warm_slow():                                                    # a day of rows, still being read
        release.wait(5)
        warmed.append(True)
    monkeypatch.setattr(ops, "warm_slow", warm_slow)

    async def probe():
        probed.append(bool(warmed))
        release.set()
        raise asyncio.CancelledError                                    # stop the loop after its first probe
    monkeypatch.setattr(ops, "probe", probe)

    async def run():
        try:
            await ops.batch()
        except asyncio.CancelledError:
            pass
        finally:
            release.set()
    asyncio.run(run())
    assert probed == [False]          # old code: [True], the first probe waited until warm_slow had returned

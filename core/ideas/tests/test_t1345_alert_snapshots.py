"""T-1345 (found by T-1336, 22 Oct): the live orchestrator database had 0 rows in idea_alert_snapshots.

Root cause: T-494 added the writer (ideas/journal.record_first_shown, "called once per annotated pending entry card") and
its table, but no production code ever called it (only test_t494_persistence did), and T-442 (17 Oct) made every GET
read-only, so the inbox read the writer was meant for cannot write at all. So the first-shown live liquidity verdict,
bid / ask and time were never journalled: replay_gate had no live verdict to compare, the paper ledger never filled
ALERT_QUOTE and the alert review / liquidity watch (T-1343 / T-1335) read an empty table.

Fix: the monitor worker pass (the one writer, T-442) records every pending entry card once, with the quote that pass
judged for the card (the liquidity watch's build_quote on risk.yaml option_quality). These tests fail on the old code
(no row is ever written). Every idea, quote and position here is SIMULATED; no Kite, no network, no orders."""
from __future__ import annotations

import asyncio
import sqlite3
from datetime import timedelta, timezone

import pytest

from ideas.ideas import journal, monitor, monitor_build
from ideas.ideas.store import IdeaStore
from ideas.tests.test_monitor_links import Tracker, at, make_idea, simulated_eligible_evidence

SYMBOL = "X26OCT100CE"


def _quote(now, bid=9.9, ask=10.0):
    return {"tradingsymbol": SYMBOL, "source": "KITE_WS_LIVE", "timestamp": (now - timedelta(seconds=5)).isoformat(),
            "lot_size": 100, "strike": 100.0, "option_type": "CE",
            "leg": {"tradingsymbol": SYMBOL, "bidprice": bid, "askPrice": ask, "lastPrice": ask,
                    "totalTradedVolume": 2_000_000, "openInterest": 9_000_000}}, None


@pytest.fixture
def env(tmp_path, monkeypatch):
    simulated_eligible_evidence(monkeypatch)
    store = IdeaStore(tmp_path / "o.sqlite3", "LIVE")
    store.initialize()
    monkeypatch.setattr(monitor, "tracker_positions", Tracker())
    store.save_ideas([make_idea("idea-1", SYMBOL, 1, "10:00")])
    return store


def _pass(store, hm: str, worker: bool = True):
    now = at(hm)
    reads = []

    async def quotes(contracts):
        reads.append([c["tradingsymbol"] for c in contracts])
        return {SYMBOL: _quote(now)}

    async def no_annotation(items):
        return None
    asyncio.run(monitor_build.build_monitor(store, "http://tracker.test", (None, None), no_annotation, now=now,
                                      bookkeeping=worker, quotes=quotes))
    return reads


def _rows(store):
    with store.connect() as conn:
        conn.row_factory = sqlite3.Row
        return [dict(r) for r in conn.execute("SELECT * FROM idea_alert_snapshots")]


def test_worker_pass_writes_one_snapshot_per_entry_card_with_verdict_and_bid_ask(env):
    store = env
    _pass(store, "10:01", worker=False)   # a GET (browser) build: T-442, never writes
    assert _rows(store) == []
    _pass(store, "10:01")
    rows = _rows(store)
    assert len(rows) == 1, "old code: record_first_shown had no caller, the table stayed empty"
    row = rows[0]
    card = store.inbox.select(statuses=["PENDING_APPROVAL"])[0]
    assert row["event_id"] == card["event_id"] and row["idea_id"] == "idea-1" and row["mode"] == "LIVE"
    assert row["event_type"] == "IDEA" and row["session"] == "2026-10-05" and row["received_at"] == card["received_at"]
    assert row["first_shown_at"] == at("10:01").astimezone(timezone.utc).isoformat()
    assert row["quote_verdict"] in ("OK", "THIN") and row["quote_source"] == "KITE_WS_LIVE"
    assert (row["bid"], row["ask"]) == (9.9, 10.0) and row["spread_pct"] is not None
    assert row["quote_missing_reason"] is None and row["idea_price"] == 10.0


def test_a_second_pass_writes_nothing_and_keeps_the_first_shown_facts(env):
    store = env
    _pass(store, "10:01")
    first = _rows(store)
    journal._shown.clear()   # a restarted process: the database row (first write wins) still holds
    _pass(store, "10:03")
    assert _rows(store) == first


def test_the_readers_of_the_journal_now_get_the_live_first_shown_quote(env):
    """T-1343 alert review / replay_gate / the session journal read this table; they now have the row."""
    from backtest.tools.replay_gate import shown_cards
    store = env
    _pass(store, "10:01")
    with store.connect() as conn:
        cards = shown_cards(conn, "2026-10-05")
    assert [c["contract"].get("tradingsymbol") for c in cards] == [SYMBOL] and cards[0]["live_verdict"] in ("OK", "THIN")
    card = store.inbox.select(statuses=["PENDING_APPROVAL"])[0]
    loaded = journal.load(store, ["idea-1"], [card["event_id"]])["idea-1"]["cards"][0]
    assert loaded["at_alert"]["bid"] == 9.9 and loaded["first_shown_at"] is not None


def test_a_card_with_no_live_quote_is_recorded_with_the_reason(env):
    store = env
    now = at("10:01")

    async def quotes(contracts):
        return {}   # the quote read gave nothing for this contract

    async def no_annotation(items):
        return None
    asyncio.run(monitor_build.build_monitor(store, "http://tracker.test", (None, None), no_annotation, now=now,
                                      bookkeeping=True, quotes=quotes))
    row = _rows(store)[0]
    assert row["quote_verdict"] == "NO_QUOTE" and row["bid"] is None and row["ask"] is None
    assert row["quote_missing_reason"].startswith("live quote verdict NO_QUOTE")

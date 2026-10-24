"""T-1288 (owner live 22 Oct 09:33): an APPROACHING option card (JUBLFOOD26NOV400PE, staged breakdown) showed NOW
UNKNOWN / "no live quote" while Insight answered LTP 16 / bid 15.5 KITE_LIVE.

Root cause pinned here: annotate_gate attached the live quote (item["liquidity"]) only to live PENDING_APPROVAL option
ENTRY rows, so a not-approvable APPROACHING notice (and a WATCHLIST watch row) never got one. Now such rows get a
display-only item["quote_display"] from ONE no-wait read per build, apart from the gate: item["liquidity"], blocked_by,
hard_to_exit and the approval stay exactly as before.

Every idea, contract and quote here is SIMULATED; no Kite, no network, no orders."""
from __future__ import annotations

import asyncio
import time as _time
from datetime import datetime, timedelta

from fastapi.testclient import TestClient

from orchestrator.api import create_app
from orchestrator.ideas import liquidity, monitor, ws_quotes
from orchestrator.ideas.series import IST
from orchestrator.ideas.store import IdeaStore
from orchestrator.tests.test_runtime import make_settings

PREFETCH = liquidity.prefetch_contract_quotes   # the real read (conftest stubs it for other tests)
NOW = datetime(2026, 10, 22, 9, 40, tzinfo=IST)
APPR = {"tradingsymbol": "SIMJUB26NOV400PE", "underlying": "SIMJUB", "strike": 400.0, "option_type": "PE",
        "lot_size": 1250, "instrument_token": 9901, "expiry": "2026-11-24", "expiry_display": "24 Nov 2026"}
ENTRY = {**APPR, "tradingsymbol": "SIMJUB26NOV420CE", "option_type": "CE", "strike": 420.0, "instrument_token": 9902}


def _quote(symbol, age_s=5.0, source="KITE_LIVE", ltp=16.0, bid=15.5, ask=16.1):
    return {"tradingsymbol": symbol, "source": source, "timestamp": (NOW - timedelta(seconds=age_s)).isoformat(),
            "lot_size": 1250, "option_type": symbol[-2:],
            "leg": {"tradingsymbol": symbol, "bidprice": bid, "askPrice": ask, "lastPrice": ltp}}


def test_display_quote_is_live_stale_or_unavailable_with_its_age_and_reason():
    live = liquidity.display_quote((_quote("A"), None), NOW)
    assert live["state"] == "LIVE" and live["display_only"] is True
    assert (live["bid"], live["ask"], live["ltp"], live["age_s"]) == (15.5, 16.1, 16.0, 5.0)
    assert live["as_of"] == (NOW - timedelta(seconds=5)).isoformat() and live["reason"] is None
    old = liquidity.display_quote((_quote("A", age_s=300), None), NOW)
    assert old["state"] == "STALE" and old["ltp"] == 16.0 and "300s old" in old["reason"]
    cached = liquidity.display_quote(({**_quote("A"), "cache_read": {"read": "STALE_CACHE", "cache_age_s": 41.0}},
                                      None), NOW)
    assert cached["state"] == "STALE" and cached["read"] == "STALE_CACHE" and "41.0s" in cached["reason"]
    replay = liquidity.display_quote((_quote("A", source="KITE_CLOSED"), None), NOW)
    assert replay["state"] == "STALE" and "not a live feed" in replay["reason"]
    none = liquidity.display_quote((None, "the live quote is being fetched in the background"), NOW)
    assert none["state"] == "UNAVAILABLE" and none["ltp"] is None and "background" in none["reason"]


def _accept(store, event_id, event_type, contract, **pay):
    store.inbox.accept(event_id=event_id, source="IDEAS", category="OPTION_IDEA", title=f"{event_type} · SIMJUB",
                       message="SIMULATED test idea", symbol="SIMJUB", event_at="2026-10-22T09:35:00+05:30",
                       payload={"idea_id": f"i-{event_id}", "kind": "OPTION", "event_type": event_type,
                                "contract": contract, **pay})


def test_approaching_option_row_gets_a_display_quote_and_no_gate_field_while_the_entry_path_is_unchanged(
        tmp_path, monkeypatch):
    """Old code: the APPROACHING row had no quote at all (no item["liquidity"], no item["quote_display"])."""
    monkeypatch.setattr(monitor, "clock", lambda: NOW)
    reads = []

    async def prefetch(contracts, client_factory=None, ws_factory=None, wait=True):
        reads.append(([c["tradingsymbol"] if isinstance(c, dict) else c for c in contracts], wait))
        return {c["tradingsymbol"]: (_quote(c["tradingsymbol"]), None) for c in contracts}
    monkeypatch.setattr(liquidity, "prefetch_contract_quotes", prefetch)
    settings = make_settings(tmp_path / "orchestrator.sqlite3", insight=False)
    store = IdeaStore(settings.database_path, "LIVE")
    store.initialize()
    _accept(store, "appr-1", "APPROACHING", APPR, price=1012.4,
            detail={"level": 1010.0, "spot": 1012.4, "distance_atr": 0.12})
    _accept(store, "idea-1", "IDEA", ENTRY, price=12.0, detail={"stop": 9.0, "targets": [15.0, 18.0]})
    with TestClient(create_app(settings)) as client:
        items = {i["event_id"]: i for i in client.get("/api/orchestrator/inbox").json()["items"]}
    appr, entry = items["appr-1"], items["idea-1"]
    q = appr["quote_display"]
    assert q["state"] == "LIVE" and q["ltp"] == 16.0 and q["bid"] == 15.5 and q["age_s"] == 5.0 and q["display_only"]
    # never a gate field: the approach row stays the not-approvable notice it was
    assert "liquidity" not in appr and "blocked_by" not in appr and "hard_to_exit" not in appr
    assert appr["approval"]["state"] == "REFUSED"
    # the entry path is unchanged: its gate quote (conftest option_quote stub) and no display block
    assert entry["liquidity"]["verdict"] == "OK" and "quote_display" not in entry
    no_wait = [r for r in reads if r[1] is False]
    assert no_wait == [(["SIMJUB26NOV400PE"], False)]               # one no-wait read, only the approach contract
    assert all("SIMJUB26NOV400PE" not in r[0] for r in reads if r[1] is not False)   # never the waiting gate read


def test_display_read_never_waits_for_insight(monkeypatch):
    """A cold cache: the row says the quote is being fetched; nothing waits for the 2 s Insight batch."""
    calls = []

    async def slow_batch(symbols, client_factory):
        calls.append(list(symbols))
        await asyncio.sleep(2.0)
        return {}

    async def no_ws(contracts, client_factory=None, timeout=1.5, **_kw):   # T-1148: display reads pass quiet=True
        return {}
    monkeypatch.setattr(liquidity, "_load_batch", slow_batch)
    monkeypatch.setattr(ws_quotes, "fetch", no_ws)
    monkeypatch.setattr(liquidity, "prefetch_contract_quotes", PREFETCH)
    rows = [{"status": "PENDING_APPROVAL", "category": "OPTION_IDEA",
             "payload": {"event_type": "APPROACHING", "kind": "OPTION", "contract": APPR}},
            {"status": "PENDING_APPROVAL", "category": "OPTION_IDEA",   # a lifecycle notice: not a display row
             "payload": {"event_type": "TARGET_1_HIT", "kind": "OPTION", "contract": ENTRY}},
            {"status": "LAPSED", "category": "OPTION_IDEA",               # off the desk: not read
             "payload": {"event_type": "APPROACHING", "kind": "OPTION", "contract": ENTRY}}]

    async def run():
        t = _time.monotonic()
        n = await liquidity.attach_display_quotes(rows, {"PENDING_APPROVAL"}, NOW)
        return n, _time.monotonic() - t
    n, took = asyncio.run(run())
    assert n == 1 and took < 0.5, took
    assert rows[0]["quote_display"]["state"] == "UNAVAILABLE" and "background" in rows[0]["quote_display"]["reason"]
    assert "quote_display" not in rows[1] and "quote_display" not in rows[2]
    assert calls == [["SIMJUB26NOV400PE"]]                        # one shared background batch


def test_a_failed_display_read_says_so_and_never_raises(monkeypatch):
    async def broken(*_a, **_kw):
        raise RuntimeError("SIMULATED")
    monkeypatch.setattr(liquidity, "prefetch_contract_quotes", broken)
    row = {"status": "PENDING_APPROVAL", "payload": {"event_type": "WATCHLIST", "kind": "OPTION", "contract": APPR}}
    assert asyncio.run(liquidity.attach_display_quotes([row], {"PENDING_APPROVAL"}, NOW)) == 1
    assert row["quote_display"]["state"] == "UNAVAILABLE" and row["quote_display"]["reason"]
    assert "liquidity" not in row and "blocked_by" not in row

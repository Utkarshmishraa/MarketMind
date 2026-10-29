"""T-2112 / T-1314 / T-2190 (live 29 Oct 10:30-10:50): Desk idea contracts had no live price in session.

Root cause, two joins:
* the held lane (queue.held, "Watch only" on the Desk: 71 of the 75 queue rows at 10:51) was read in _monitor_finish
  AFTER the cards were quoted, so no held card ever reached a quote read (T-1437 / T-1972 RECURRING): the Desk card
  of AXISBANK26NOV1230CE (held, ACTIVATED) read "NOW UNKNOWN" while its case file carried a live stream quote;
* the paper line (desk_action.paper_block) read only the gate quote item["liquidity"], so every watch-only card (held,
  watch, notices: they carry item["quote_display"]) said "Paper result unknown: no live price", even TATAELXSI 3850 CE
  with a LIVE bid 98.05 on the card.
Plus the stream leases covered only the ideas' own open / waiting contracts, not a held card whose idea had ended.

The T-1972 fix (21d4d57b) moved the held lane's read and the Desk lanes emptied live (reverted 09:32). The lane-identity
tests below pin the lesson: the quote step never adds, drops or moves a lane row.

Fixed clock, synthetic ideas and quotes only (SIMULATED test data). No Kite, no network, no orders."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from orchestrator.api import create_app
from orchestrator.ideas import desk_action, liquidity, monitor
from orchestrator.ideas.series import IST
from orchestrator.ideas.stream_leases import lease_targets
from orchestrator.tests.test_backtest_gate import gate_root, live_store  # noqa: F401
from orchestrator.tests.test_backtest_gate_enforce import set_mode
from orchestrator.tests.test_runtime import make_settings
from orchestrator.tests.test_t1357_negative_expectancy_hold import by_key, cells, negative_store, scenario  # noqa: F401
from orchestrator.tests.test_t2111_desk_action import take_card

NOW = datetime(2026, 10, 1, 10, 55, tzinfo=IST)
LANES = ("items", "blocked", "hard_to_exit", "held", "notices", "watch")


def _store(tmp_path, monkeypatch):
    monkeypatch.setattr(monitor, "clock", lambda: NOW)
    set_mode(monkeypatch, "enforce_negative", allow_override=True)
    store = negative_store(tmp_path / "live.sqlite3")
    created = by_key(store.save_ideas(scenario()))
    held = {c["event_id"]: c for c in created.values() if c["status"] == "HELD_BACKTEST"}
    assert held and any(c["status"] == "PENDING_APPROVAL" for c in created.values())   # more than one lane fills
    return held


def _bodies(tmp_path):
    with TestClient(create_app(make_settings(tmp_path / "live.sqlite3", insight=False))) as client:
        return [client.get("/api/orchestrator/monitor", params=p).json() for p in ({}, {"view": "desk"})]


def _lanes(body) -> dict:
    return {lane: [r["event_id"] for r in body["queue"][lane]] for lane in LANES}


def _live_prefetch(monkeypatch, reads: list):
    async def prefetch(contracts, client_factory=None, ws_factory=None, wait=True):
        reads.append([c["tradingsymbol"] for c in contracts])
        return {c["tradingsymbol"]: ({"tradingsymbol": c["tradingsymbol"], "source": "KITE_WS_LIVE",
                                      "timestamp": (NOW - timedelta(seconds=2)).isoformat(),
                                      "leg": {"bidprice": 48.5, "askPrice": 49.0, "lastPrice": 48.8}}, None)
                for c in contracts}
    monkeypatch.setattr(liquidity, "prefetch_contract_quotes", prefetch)
    monkeypatch.setattr(liquidity, "market_closed", lambda now: False)


def test_held_cards_get_the_stream_quote_and_the_paper_line_uses_it(tmp_path, cells, monkeypatch):  # noqa: F811
    held = _store(tmp_path, monkeypatch)
    reads: list = []
    _live_prefetch(monkeypatch, reads)
    for body in _bodies(tmp_path):
        rows = {r["event_id"]: r for r in body["queue"]["held"]}
        assert set(rows) == set(held)
        for row in rows.values():
            q = row.get("quote_display")
            assert isinstance(q, dict), row["event_id"]   # old code: no quote block on any held card
            assert (q["state"], q["bid"], q["ask"], q["ltp"]) == ("LIVE", 48.5, 49.0, 48.8)
            assert "liquidity" not in row                  # display only, never a gate field
            assert row["desk_action"] == "WATCH"           # a held card is never TAKE
            # old code: "Paper result unknown: no live price (paper)" although the premium is on the card
            assert row["paper"] and not row["paper"].startswith("Paper result unknown"), row["paper"]
            assert "(paper)" in row["paper"]
    held_symbols = {h["payload"]["contract"]["tradingsymbol"] for h in held.values()}
    assert any(held_symbols <= set(r) for r in reads)   # one no-wait read carried every held contract


def test_the_quote_step_never_changes_a_lane_row(tmp_path, cells, monkeypatch):  # noqa: F811
    """The T-1972 lesson: every lane's rows (ids and order) are identical with no quote step, the live quote step, a
    quote read that fails and one that hangs past its budget."""
    _store(tmp_path, monkeypatch)

    async def no_quotes(store, cfg, now):
        return {}
    with monkeypatch.context() as m:
        m.setattr(monitor, "held_display_quotes", no_quotes)   # the build without the held quote join (old code)
        before = [_lanes(b) for b in _bodies(tmp_path)]
    assert before[0]["held"] and before[0]["items"] + before[0]["blocked"] + before[0]["hard_to_exit"]

    _live_prefetch(monkeypatch, [])
    assert [_lanes(b) for b in _bodies(tmp_path)] == before

    async def broken(*a, **k):
        raise RuntimeError("quote service down")
    monkeypatch.setattr(liquidity, "prefetch_contract_quotes", broken)
    assert [_lanes(b) for b in _bodies(tmp_path)] == before

    async def hangs(*a, **k):
        await asyncio.sleep(30)
    monkeypatch.setattr(liquidity, "prefetch_contract_quotes", hangs)
    monkeypatch.setattr(monitor, "HELD_QUOTE_BUDGET_S", 0.05)
    bodies = _bodies(tmp_path)
    assert [_lanes(b) for b in bodies] == before
    for row in bodies[1]["queue"]["held"]:   # a slow read is said, never a silent blank
        assert row["quote_display"]["state"] == "UNAVAILABLE" and "did not answer" in row["quote_display"]["reason"]
        assert row["paper"] == "Paper result unknown: no live price (paper)"


def test_after_the_close_held_cards_show_the_last_premium_and_paper_says_so(tmp_path, cells, monkeypatch):  # noqa: F811
    _store(tmp_path, monkeypatch)
    stamp = datetime(2026, 10, 1, 15, 29, tzinfo=IST)

    async def stored(symbols, now):
        return {s: {"tradingsymbol": s, "source": "KITE_WS_LIVE", "timestamp": stamp.isoformat(),
                    "leg": {"bidprice": 40.0, "askPrice": 41.0, "lastPrice": 40.5}} for s in symbols}

    async def no_fetch(*a, **k):
        raise AssertionError("nothing is fetched while the market is closed")
    monkeypatch.setattr(liquidity, "market_closed", lambda now: True)
    monkeypatch.setattr(liquidity, "last_stored_quotes", stored)
    monkeypatch.setattr(liquidity, "prefetch_contract_quotes", no_fetch)
    for body in _bodies(tmp_path):
        for row in body["queue"]["held"]:
            assert row["quote_display"]["state"] == "MARKET_CLOSED" and row["quote_display"]["ltp"] == 40.5
            assert row["paper"].endswith("market closed: last premium 15:29"), row["paper"]


def _watch_card(state: str, **quote) -> dict:
    card = take_card(status="HELD_BACKTEST")
    card.pop("liquidity")
    card["quote_display"] = {"display_only": True, "state": state, "bid": None, "ask": None, "ltp": None,
                             "as_of": datetime(2026, 10, 28, 5, 0, tzinfo=timezone.utc).isoformat(), "age_s": 4.0,
                             "reason": None, **quote}
    return card


def test_paper_line_reads_the_display_quote_but_take_never_does():
    live = _watch_card("LIVE", bid=124.0, ask=124.4, ltp=124.2)
    # old code: "Paper result unknown: no live price (paper)"
    assert desk_action.paper_block(live).startswith("If bought at the trigger: +₹232 / lot (paper)")
    stale = desk_action.paper_block(_watch_card("STALE", bid=124.0, ask=124.4, ltp=124.2, age_s=75.0))
    assert stale.startswith("If bought at the trigger") and stale.endswith("price 75 s old")
    quiet = desk_action.paper_block(_watch_card("LAST_TRADE", ltp=110.0))
    assert quiet.startswith("Not triggered yet (paper)") and quiet.endswith("last trade 10:30, no update since")
    assert desk_action.paper_block(_watch_card("UNAVAILABLE", reason="no quote")) == \
        "Paper result unknown: no live price (paper)"
    # TAKE still needs the gate quote: a PENDING card with only a display quote stays WATCH on its liquidity reason
    pending = {**live, "status": "PENDING_APPROVAL"}
    out = desk_action.verdict(pending, "items")
    assert out["desk_action"] == "WATCH" and out["watch_reason"].startswith("No live quote")
    # with a gate quote the gate quote wins and the line has no basis note
    gated = take_card()
    gated["quote_display"] = _watch_card("STALE", ltp=1.0)["quote_display"]
    assert desk_action.paper_block(gated).startswith("If bought at the trigger: +₹32 / lot (paper)")
    assert "old" not in desk_action.paper_block(gated)


def test_desk_cards_are_leased_into_the_stream_in_c():
    def card(token, symbol, status="HELD_BACKTEST", category="OPTION_IDEA"):
        return {"status": status, "category": category,
                "payload": {"kind": "OPTION", "contract": {"instrument_token": token, "tradingsymbol": symbol,
                                                           "exchange": "NFO"}}}
    active = [{"kind": "OPTION", "status": "ACTIVE", "contract": {"instrument_token": 1, "tradingsymbol": "A26NOV1CE",
                                                                  "exchange": "NFO"}}]
    cards = [card(1, "A26NOV1CE"), card(2, "DLF26NOV680CE"), card(3, "AXISBANK26NOV1230CE", "PENDING_APPROVAL"),
             card(4, "X", category="STOCK_IDEA") | {"payload": {"kind": "EQUITY"}}]
    targets = lease_targets(active, [], [], desk_cards=cards)
    # old code: a held card whose idea had ended (DLF) or a pending card not in the idea lists was never leased
    assert targets == {"D": {1: "A26NOV1CE"}, "C": {2: "DLF26NOV680CE", 3: "AXISBANK26NOV1230CE"}}
    assert lease_targets(active, [], []) == {"D": {1: "A26NOV1CE"}, "C": {}}   # without cards: unchanged


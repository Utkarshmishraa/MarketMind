"""T-1972 (RECURRING, T-1437): every Desk card in the held lane (status HELD_BACKTEST, queue.held) read "no live quote".

Root cause pinned here: build_monitor annotated state["pending"] only, and _monitor_finish read the held rows from the
store after that, so no held card ever reached a quote read. The T-1437 fix (34c3075b) widened the display-quote rule
(liquidity._display_contract) to HELD_BACKTEST and was tested on that function alone; the route never passed it a held
row. Now the held rows are read before the cards are annotated and get the display premium through the same function
the watch / notice cards use (liquidity.attach_display_quotes), in session and after the close.

Old code: queue.held rows of GET /api/orchestrator/monitor (default and view=desk) had no quote_display at all.

Fixed clock, synthetic ideas and quotes only (SIMULATED test data). Nothing reaches Kite or any network and nothing
places orders."""
from datetime import datetime, timedelta

from fastapi.testclient import TestClient

from orchestrator.api import create_app
from orchestrator.ideas import liquidity, monitor
from orchestrator.ideas.series import IST
from orchestrator.tests.test_backtest_gate import gate_root, live_store  # noqa: F401
from orchestrator.tests.test_backtest_gate_enforce import set_mode
from orchestrator.tests.test_runtime import make_settings
from orchestrator.tests.test_t1357_negative_expectancy_hold import by_key, cells, negative_store, scenario  # noqa: F401

NOW = datetime(2026, 10, 1, 10, 55, tzinfo=IST)


def _held_store(tmp_path, monkeypatch):
    monkeypatch.setattr(monitor, "clock", lambda: NOW)
    set_mode(monkeypatch, "enforce_negative", allow_override=True)
    store = negative_store(tmp_path / "live.sqlite3")
    created = by_key(store.save_ideas(scenario()))
    held = {created[k]["event_id"]: created[k] for k in ("neg1:NEW_IDEA", "unk1:NEW_IDEA")}
    assert {h["status"] for h in held.values()} == {"HELD_BACKTEST"}
    return held


def _held_rows(tmp_path):
    with TestClient(create_app(make_settings(tmp_path / "live.sqlite3", insight=False))) as client:
        bodies = [client.get("/api/orchestrator/monitor", params=p).json() for p in ({}, {"view": "desk"})]
    return [{r["event_id"]: r for r in b["queue"]["held"]} for b in bodies]


def test_held_lane_option_cards_get_the_live_display_quote(tmp_path, cells, monkeypatch):  # noqa: F811
    held = _held_store(tmp_path, monkeypatch)
    answered = {h["payload"]["contract"]["tradingsymbol"] for h in held.values()
                if h["payload"]["idea_id"] == "neg1"}
    reads = []

    async def prefetch(contracts, client_factory=None, ws_factory=None, wait=True):
        reads.append(wait)
        return {c["tradingsymbol"]: ({"tradingsymbol": c["tradingsymbol"], "source": "KITE_LIVE",
                                      "timestamp": (NOW - timedelta(seconds=4)).isoformat(),
                                      "leg": {"bidprice": 48.5, "askPrice": 49.0, "lastPrice": 48.8}}, None)
                for c in contracts if c["tradingsymbol"] in answered}
    monkeypatch.setattr(liquidity, "prefetch_contract_quotes", prefetch)
    monkeypatch.setattr(liquidity, "market_closed", lambda now: False)
    for rows in _held_rows(tmp_path):
        assert set(rows) == set(held)
        for event_id, row in rows.items():
            q = row.get("quote_display")
            assert isinstance(q, dict), row.get("payload", {}).get("idea_id")   # old code: no quote block at all
            if held[event_id]["payload"]["idea_id"] == "neg1":
                assert (q["state"], q["bid"], q["ask"], q["ltp"]) == ("LIVE", 48.5, 49.0, 48.8)
                assert q["age_s"] is not None
            else:   # no answer for this contract: no price, with the reason (never a silent blank)
                assert q["ltp"] is None and q["reason"]
            assert "liquidity" not in row and "blocked_by" not in row   # display only, never a gate field
            assert row["desk_action"] == "WATCH"
    assert reads   # the held cards were read (old code: their contracts never reached a quote read)


def test_held_lane_after_the_close_shows_the_last_premium(tmp_path, cells, monkeypatch):  # noqa: F811
    held = _held_store(tmp_path, monkeypatch)
    stamp = (NOW - timedelta(hours=1)).isoformat()

    async def stored(symbols, now):
        return {s: {"tradingsymbol": s, "source": "KITE_LIVE", "timestamp": stamp,
                    "leg": {"bidprice": 40.0, "askPrice": 41.0, "lastPrice": 40.5}} for s in symbols}

    async def no_fetch(*a, **k):
        raise AssertionError("nothing is fetched while the market is closed")
    monkeypatch.setattr(liquidity, "market_closed", lambda now: True)
    monkeypatch.setattr(liquidity, "last_stored_quotes", stored)
    monkeypatch.setattr(liquidity, "prefetch_contract_quotes", no_fetch)
    for rows in _held_rows(tmp_path):
        assert set(rows) == set(held)
        for row in rows.values():
            q = row["quote_display"]
            assert q["state"] == "MARKET_CLOSED" and q["ltp"] == 40.5 and q["reason"].startswith("market closed")

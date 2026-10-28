"""Closed-market fix: after the close (and before the open) every option idea card carries its LAST premium, never "no live quote".

Live 23 Oct night: idea headers said "NOW UNKNOWN · distance to entry unknown (no live price)" and HELD Evidence
"Premium now: no live quote" although each contract had a last premium. Root cause pinned here: the display quote
(liquidity.display_quote / attach_display_quotes) had no closed-market state; the no-wait read answers only inside the
60 s quote budget, so after the close every card fell to UNAVAILABLE, and a card with a gate quote got none at all.
Now, outside the F&O continuous session, every option idea row gets state MARKET_CLOSED with the last stored premium
(this process's last live quote, else the recorded quote tape) and its time, and the distance to the entry from it.
Nothing is fetched while closed. In session the existing rules apply.

Every idea, contract and quote here is SIMULATED; no Kite, no network, no orders."""
from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta

import pytest

from orchestrator.ideas import liquidity
from orchestrator.ideas.read_views import FULL_STATUSES
from orchestrator.ideas.series import IST
from orchestrator.inbox import HELD_BACKTEST
from quote_tape import DESK_TAPE_FILE, TAPE_FILE, QuoteTape

AFTER_CLOSE = datetime(2026, 10, 23, 19, 30, tzinfo=IST)     # a trading Friday, after the close
PRE_OPEN = datetime(2026, 10, 26, 8, 40, tzinfo=IST)         # the next trading day (Monday), before the open
SATURDAY = datetime(2026, 10, 24, 11, 0, tzinfo=IST)
IN_SESSION = datetime(2026, 10, 23, 10, 5, tzinfo=IST)
LAST_TRADE = datetime(2026, 10, 23, 15, 29, 40, tzinfo=IST)


def _contract(symbol):
    return {"tradingsymbol": symbol, "underlying": "SIMCLS", "strike": 500.0, "option_type": "PE", "lot_size": 500,
            "instrument_token": 9921, "expiry": "2026-11-24"}


def _row(symbol, status=HELD_BACKTEST, event="ACTIVATED", entry=40.0, **extra):
    return {"status": status, "category": "OPTION_IDEA",
            "payload": {"event_type": event, "kind": "OPTION", "price": entry, "contract": _contract(symbol)}, **extra}


def _quote(symbol, ltp, at, source="KITE_WS_LIVE"):
    return {"tradingsymbol": symbol, "source": source, "timestamp": at.isoformat(),
            "leg": {"bidprice": ltp - 0.2, "askPrice": ltp + 0.2, "lastPrice": ltp}}


@pytest.fixture(autouse=True)
def _clean(monkeypatch, tmp_path):
    liquidity.CACHE.clear()
    liquidity._TAPE_READERS.clear()
    monkeypatch.setattr(liquidity, "_TAPE", QuoteTape(None, DESK_TAPE_FILE))
    calls = []

    async def no_fetch(*args, **kwargs):   # nothing may be fetched while the market is closed
        calls.append(args)
        raise AssertionError("prefetch_contract_quotes called while the market is closed")
    monkeypatch.setattr(liquidity, "prefetch_contract_quotes", no_fetch)
    yield calls
    liquidity.CACHE.clear()
    liquidity._TAPE_READERS.clear()


def test_after_the_close_every_option_card_shows_its_last_premium_and_distance(_clean):
    """Old code: the held row was UNAVAILABLE (and fetched from Insight), the gate-quoted row got no display quote."""
    liquidity._store("SIMCLS26NOV500PE", 0.0, (_quote("SIMCLS26NOV500PE", 38.0, LAST_TRADE), None))
    rows = [_row("SIMCLS26NOV500PE"),
            _row("SIMCLS26NOV500PE", status="PENDING_APPROVAL", event="NEW_IDEA", entry=42.0,
                 liquidity={"verdict": "NO_QUOTE"})]
    assert asyncio.run(liquidity.attach_display_quotes(rows, FULL_STATUSES, AFTER_CLOSE)) == 2
    held, pending = rows[0]["quote_display"], rows[1]["quote_display"]
    assert held["state"] == "MARKET_CLOSED" and held["display_only"] is True
    assert held["ltp"] == held["last_premium"] == 38.0 and held["last_premium_at"] == LAST_TRADE.isoformat()
    assert held["vs_entry_pct"] == -5.0 and "15:29" in held["reason"] and held["read"] == "LAST_LIVE"
    assert pending["state"] == "MARKET_CLOSED" and pending["vs_entry_pct"] == pytest.approx(-9.52, abs=0.01)
    assert rows[1]["liquidity"] == {"verdict": "NO_QUOTE"}           # the gate's own field is never touched
    assert _clean == []                                               # no Kite / Insight read


def test_pre_open_reads_the_last_premium_from_the_recorded_tape(monkeypatch, tmp_path, _clean):
    """A restart overnight empties the memory: the last taped line of the latest session answers (no Kite call)."""
    day = tmp_path / "2026-10-23"
    day.mkdir()
    lines = [(LAST_TRADE - timedelta(minutes=5), 36.5), (LAST_TRADE, 37.25)]
    (day / DESK_TAPE_FILE).write_text("".join(json.dumps({"r": at.isoformat(), "q": _quote("SIMCLS26NOV500PE", p, at)})
                                               + "\n" for at, p in lines), encoding="utf-8")
    (day / TAPE_FILE).write_text(json.dumps({"r": LAST_TRADE.isoformat(), "q": _quote(
        "SIMCLS26NOV520PE", 12.0, LAST_TRADE, "KITE_LIVE")}) + "\n", encoding="utf-8")
    (tmp_path / "2026-10-26").mkdir()                                 # today's folder exists, nothing taped yet
    monkeypatch.setattr(liquidity, "_TAPE", QuoteTape(tmp_path, DESK_TAPE_FILE))
    rows = [_row("SIMCLS26NOV500PE"), _row("SIMCLS26NOV520PE", entry=10.0), _row("SIMCLS26NOV540PE")]
    assert asyncio.run(liquidity.attach_display_quotes(rows, FULL_STATUSES, PRE_OPEN)) == 3
    a, b, none = (r["quote_display"] for r in rows)
    assert a["state"] == "MARKET_CLOSED" and a["ltp"] == 37.25 and a["read"] == "TAPE" and a["source"] == "KITE_WS_LIVE"
    assert a["as_of"] == LAST_TRADE.isoformat() and a["vs_entry_pct"] == pytest.approx(-6.88, abs=0.01)
    assert b["ltp"] == 12.0 and b["vs_entry_pct"] == 20.0             # Insight's own tape file counts too
    assert none["state"] == "MARKET_CLOSED" and none["ltp"] is None and "no stored quote" in none["reason"]
    assert _clean == []


def test_a_weekend_is_closed_and_the_session_keeps_the_existing_rules(monkeypatch, _clean):
    assert liquidity.market_closed(SATURDAY) and liquidity.market_closed(AFTER_CLOSE) and liquidity.market_closed(PRE_OPEN)
    assert not liquidity.market_closed(IN_SESSION)
    reads = []

    async def prefetch(contracts, client_factory=None, ws_factory=None, wait=True):
        reads.append([c["tradingsymbol"] for c in contracts])
        return {}
    monkeypatch.setattr(liquidity, "prefetch_contract_quotes", prefetch)
    rows = [_row("SIMCLS26NOV500PE"), _row("SIMCLS26NOV520PE", status="PENDING_APPROVAL", event="NEW_IDEA",
                                           liquidity={"verdict": "OK"})]
    assert asyncio.run(liquidity.attach_display_quotes(rows, FULL_STATUSES, IN_SESSION)) == 1
    assert rows[0]["quote_display"]["state"] == "UNAVAILABLE" and "quote_display" not in rows[1]
    assert reads == [["SIMCLS26NOV500PE"]]

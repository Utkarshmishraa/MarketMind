"""T-1437: a Desk card the backtest gate held (status HELD_BACKTEST) said "no live quote".

Root cause pinned here: liquidity._display_contract attached item["quote_display"] only to APPROACHING / WATCHLIST
event rows, while a held card is a NEW_IDEA / ACTIVATED event with status HELD_BACKTEST. The gate's own quote read
(item["liquidity"]) runs only for PENDING_APPROVAL rows, so a held card got neither. Now a held option row gets the same
display-only premium; the option, contract and existing-gate-quote checks are unchanged.

Every idea, contract and quote here is SIMULATED; no Kite, no network, no orders."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta

from orchestrator.ideas import liquidity
from orchestrator.ideas.read_views import FULL_STATUSES
from orchestrator.ideas.series import IST
from orchestrator.inbox import HELD_BACKTEST

NOW = datetime(2026, 10, 23, 10, 5, tzinfo=IST)
HELD = {"tradingsymbol": "SIMHLD26NOV500CE", "underlying": "SIMHLD", "strike": 500.0, "option_type": "CE",
        "lot_size": 500, "instrument_token": 9911, "expiry": "2026-11-24"}


def _row(event_type, status=HELD_BACKTEST, contract=HELD, **extra):
    return {"status": status, "category": "OPTION_IDEA",
            "payload": {"event_type": event_type, "kind": "OPTION", "contract": contract}, **extra}


def _stub(monkeypatch, reads):
    async def prefetch(contracts, client_factory=None, ws_factory=None, wait=True):
        reads.append(([c["tradingsymbol"] for c in contracts], wait))
        return {c["tradingsymbol"]: ({"tradingsymbol": c["tradingsymbol"], "source": "KITE_LIVE",
                                      "timestamp": (NOW - timedelta(seconds=3)).isoformat(),
                                      "leg": {"bidprice": 21.5, "askPrice": 22.0, "lastPrice": 21.8}}, None)
                for c in contracts}
    monkeypatch.setattr(liquidity, "prefetch_contract_quotes", prefetch)


def test_held_backtest_new_idea_and_activated_rows_get_a_display_quote(monkeypatch):
    """Old code: both held rows returned 0 annotated and carried no quote_display."""
    reads = []
    _stub(monkeypatch, reads)
    rows = [_row("NEW_IDEA"), _row("ACTIVATED", contract={**HELD, "tradingsymbol": "SIMHLD26NOV520CE"})]
    assert asyncio.run(liquidity.attach_display_quotes(rows, FULL_STATUSES, NOW)) == 2
    for row in rows:
        q = row["quote_display"]
        assert q["state"] == "LIVE" and q["ltp"] == 21.8 and q["bid"] == 21.5 and q["display_only"] is True
        assert "liquidity" not in row and "blocked_by" not in row and "hard_to_exit" not in row
    assert reads == [(["SIMHLD26NOV500CE", "SIMHLD26NOV520CE"], False)]   # one no-wait read


def test_held_rule_keeps_the_option_contract_and_gate_quote_checks(monkeypatch):
    reads = []
    _stub(monkeypatch, reads)
    gate = {"verdict": "OK"}
    rows = [{"status": HELD_BACKTEST, "category": "EQUITY_IDEA",                 # not an option
             "payload": {"event_type": "NEW_IDEA", "kind": "EQUITY"}},
            _row("NEW_IDEA", contract=None),                                  # no contract
            _row("NEW_IDEA", contract={"strike": 500.0}),                     # contract without a symbol
            _row("NEW_IDEA", liquidity=gate),                                 # already has the gate quote
            _row("NEW_IDEA", status="PENDING_APPROVAL")]                      # an approvable entry: the gate's path
    assert asyncio.run(liquidity.attach_display_quotes(rows, FULL_STATUSES, NOW)) == 0
    assert all("quote_display" not in r for r in rows) and rows[3]["liquidity"] is gate and reads == []

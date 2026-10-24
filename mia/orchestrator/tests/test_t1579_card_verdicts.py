"""T-1579 (approvals study 24 Oct 2026): each entry card's quote and risk-gate verdict are stored when the worker pass
first sees it pending, held or refused (journal.idea_card_verdicts, first write wins, bounded), and the review reads
them back (journal.load: cards[].at_queue). Old code: the verdict and the quote were worked out on read and lost, so
the study could count them only where a first-shown quote happened to exist (no volume, OI, age or gate checks).

Synthetic cells, ideas and quotes only (SIMULATED test data). Nothing reaches Kite or any network and nothing places
orders.
"""
import asyncio
import json
import sqlite3
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from orchestrator.api import create_app
from orchestrator.ideas import journal, liquidity
from orchestrator.ideas.series import IST
from orchestrator.tests.test_backtest_gate import daily, gate_root, good_cell, idea, live_store  # noqa: F401
from orchestrator.tests.test_backtest_gate_enforce import set_mode
from orchestrator.tests.test_runtime import make_settings
from orchestrator.tests.test_t1357_negative_expectancy_hold import by_key, cells, negative_store, scenario  # noqa: F401

NOW = datetime(2026, 10, 1, 10, 55, tzinfo=IST)


def thin_quote(*_a, **_k):
    async def run():
        # T-1605: priced at the card (entry 51, stop 42) so the quote is only thin; a held card's approval reads it now
        return {"verdict": "THIN", "bid": 50.0, "ask": 52.0, "ltp": 51.0, "spread_pct": 3.9, "volume_lots": 2,
                "oi_lots": 48, "lot_size": 350, "as_of": (NOW - timedelta(seconds=12)).isoformat(),
                "source": "SIMULATED", "reasons": ["volume 2 lots below minimum 100"]}
    return run()


def rows(path):
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    try:
        return {r["event_id"]: dict(r) for r in conn.execute("SELECT * FROM idea_card_verdicts")}
    finally:
        conn.close()


def test_worker_pass_stores_quote_and_gate_verdict_of_pending_and_held_cards_once(tmp_path, cells, monkeypatch):  # noqa: F811
    from orchestrator.ideas import monitor
    monkeypatch.setattr(monitor, "clock", lambda: NOW)
    monkeypatch.setattr(liquidity, "option_quote", thin_quote)
    set_mode(monkeypatch, "enforce_negative", allow_override=True)
    path = tmp_path / "live.sqlite3"
    store = negative_store(path)
    created = by_key(store.save_ideas(scenario()))
    held, pending = created["neg1:NEW_IDEA"], created["good1:NEW_IDEA"]
    assert held["status"] == "HELD_BACKTEST" and pending["status"] == "PENDING_APPROVAL"
    with TestClient(create_app(make_settings(path, insight=False))):   # builds the router: registers the annotation
        written = asyncio.run(journal.record_new_card_verdicts(store, NOW))
        assert written >= 2
        got = rows(path)
        h, p = got[held["event_id"]], got[pending["event_id"]]
        for row in (h, p):
            assert (row["quote_verdict"], row["bid"], row["ask"], row["ltp"], row["spread_pct"]) == ("THIN", 50.0, 52.0, 51.0, 3.9)
            assert (row["volume_lots"], row["oi_lots"], row["quote_age_s"]) == (2, 48, 12.0)
            assert row["risk_verdict"] in ("PASS", "BLOCK", "UNAVAILABLE")
            checks = json.loads(row["risk_checks_json"])
            assert checks and all(set(c) == {"name", "status", "value", "limit", "unit"} for c in checks)
            assert row["mode"] == "LIVE" and row["session"] == "2026-10-01" and row["recorded_at"]
        assert h["inbox_status"] == "HELD_BACKTEST" and h["approval_state"] == "OVERRIDE"
        assert any(r.startswith("Held by the backtest gate: the backtest loses money after costs")
                   for r in json.loads(h["approval_reasons_json"]))
        assert p["inbox_status"] == "PENDING_APPROVAL" and p["approval_state"] in ("OK", "OVERRIDE", "REFUSED")
        # thin quote on a pending option card: the gate's option checks carry their value and limit
        assert any(c["status"] == "FAIL" and c["limit"] is not None for c in json.loads(p["risk_checks_json"]))
        # first write wins: a later pass writes nothing and changes nothing
        assert asyncio.run(journal.record_new_card_verdicts(store, NOW + timedelta(minutes=5))) == 0
        assert rows(path) == got
        # the review reads it back
        loaded = journal.load(store, [held["payload"]["idea_id"]])[held["payload"]["idea_id"]]
        card = next(c for c in loaded["cards"] if c["event_id"] == held["event_id"])
        assert card["at_queue"]["approval_state"] == "OVERRIDE" and card["at_queue"]["oi_lots"] == 48
        assert card["at_queue"]["risk_checks"] == json.loads(h["risk_checks_json"])


def test_a_row_is_bounded_and_never_invents_a_quote():
    at = datetime(2026, 10, 1, 5, 25, tzinfo=timezone.utc)
    item = {"event_id": "e1", "status": "PENDING_APPROVAL", "event_at": at.isoformat(), "received_at": at.isoformat(),
            "payload": {"idea_id": "i1", "event_type": "NEW_IDEA"},
            "risk_gate": {"verdict": "BLOCK", "checks": [{"name": f"c{i}", "status": "FAIL", "value": {"x": 1},
                                                          "limit": 2, "unit": "lots", "reason": "r" * 900}
                                                         for i in range(100)]},
            "approval": {"state": "REFUSED", "never": ["n" * 900] * 30, "override": []}}
    row = journal.verdict_row(item, at)
    checks, reasons = json.loads(row["risk_checks_json"]), json.loads(row["approval_reasons_json"])
    assert len(checks) == journal.CHECKS_MAX and len(reasons) == journal.REASONS_MAX
    assert all(len(r) == journal.TEXT_MAX for r in reasons)
    assert checks[0] == {"name": "c0", "status": "FAIL", "value": "{'x': 1}", "limit": 2.0, "unit": "lots"}
    assert (row["bid"], row["ask"], row["volume_lots"], row["quote_age_s"]) == (None, None, None, None)
    assert row["quote_missing_reason"] == "no live quote fetched for this card"


def test_t1629_the_row_stores_the_quote_the_card_showed_and_reads_no_second_quote(tmp_path, cells, monkeypatch):  # noqa: F811
    """T-1629: the journal had its own held-card quote read (a T-1579 workaround) because the annotation quoted pending
    cards only. T-1605 made the annotation quote held cards too, so the workaround is deleted: the journal never calls
    liquidity.option_quote itself, and a card the annotation left unquoted is stored as unquoted (never a quote the
    card did not show). Old code: option_quote was called here for the held card and its quote stored."""
    from orchestrator.ideas import monitor
    monkeypatch.setattr(monitor, "clock", lambda: NOW)
    set_mode(monkeypatch, "enforce_negative", allow_override=True)
    path = tmp_path / "live.sqlite3"
    store = negative_store(path)
    held = by_key(store.save_ideas(scenario()))["neg1:NEW_IDEA"]
    assert held["status"] == "HELD_BACKTEST"
    calls = []

    def counted_quote(*a, **k):
        calls.append(a)
        return thin_quote(*a, **k)
    monkeypatch.setattr(liquidity, "option_quote", counted_quote)

    async def annotate_without_quote(items):
        for item in items:
            item["approval"] = {"state": "OVERRIDE", "never": [], "override": ["held"]}
    monkeypatch.setattr(journal, "_annotator", {"fn": annotate_without_quote})
    assert asyncio.run(journal.record_new_card_verdicts(store, NOW)) >= 1
    assert calls == []
    row = rows(path)[held["event_id"]]
    assert (row["bid"], row["ask"], row["quote_verdict"]) == (None, None, None)
    assert row["quote_missing_reason"] == "no live quote fetched for this card"

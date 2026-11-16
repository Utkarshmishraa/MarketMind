"""T-1588: the held-idea paper track. Every idea the backtest gate held is scored on paper like an entered one (recorded
ask at the trigger, recorded bid at the exit, costs), as its own HELD track per family and market type; promotion is
manual and one day never passes it.

Live case (23 Oct 2026 backup, read only): 103 held option ideas entered on a strongly trending day and 53 reached T1
first. The paper ledger scored them at the CANDLE exit price with fallback slippage (no tape read), and nothing told
held from released, so "the gate held winners" could be neither measured nor answered. Before T-1588
ideas.held_track did not exist, so every test here failed. SIMULATED fixtures; no Kite, no network, no orders."""
from __future__ import annotations

import json
from datetime import date, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from ideas import held_track as ht
from ideas import paper_ledger as pl
from ideas.ideas.store import IdeaStore
from ideas.tests.test_t1343_alert_review import ledger_row
from option_charges import load_costs

COSTS = load_costs()
RULE = ht.promotion_rule()
DAY = "2026-10-23"
GATE = {"code": "UNPROVEN_FAMILY", "mode": "enforce_negative", "cell": {"own": None, "peer": None},
        "older_version": {"expectancy": -288.07, "stressed_expectancy": -650.0, "regime_key": "TREND_DOWN|HIGH_VOL|ALIGNED",
                          "n": 937, "source": "PEER"}}


class Tape:
    """Recorded quotes {symbol: [(recorded_at, bid, ask)]}; quote_at = the latest at or before ``at`` (quote_tape)."""

    def __init__(self, quotes):
        self.quotes = quotes

    def quote_at(self, symbol, at, relabel=True):
        from ideas.clock import parse_aware
        found = [q for q in self.quotes.get(symbol, []) if parse_aware(q[0]) <= at]
        if not found:
            return None
        rec, bid, ask = found[-1]
        return {"leg": {"bidprice": bid, "askPrice": ask}, "replay": {"recorded_at": rec}}

    def quotes_between(self, symbol, start, end):
        from ideas.clock import parse_aware
        return [{"leg": {"bidprice": bid, "askPrice": ask}, "replay": {"recorded_at": rec}}
                for rec, bid, ask in self.quotes.get(symbol, []) if start <= parse_aware(rec) <= end]


def inbox(store, event_id, idea_id, event_type, status, gate=GATE, category="OPTION_IDEA"):
    with store.inbox.connect() as conn:
        conn.execute("INSERT INTO notification_inbox (event_id, received_at, source, category, symbol, test, title, "
                     "message, payload_json, status) VALUES (?,?,?,?,?,?,?,?,?,?)",
                     (event_id, f"{DAY}T05:00:00+00:00", "IDEAS", category, "X", 0, "t", "m",
                      json.dumps({"idea_id": idea_id, "event_type": event_type, "backtest_gate": gate}), status))


def held_ledger_row(idea_id="h1", session=DAY, outcome="T1_BEFORE_STOP", exit_fill=60.5, regime="TREND_DOWN"):
    row = ledger_row(idea_id, "HAVELLS", "HAVELLS26NOV1030PE", "STAGED_BREAKDOWN", 37.5, 30.0, 45.0,
                     f"{session}T10:45:00+05:30", outcome=outcome, session=session)
    row.update(exit_at=f"{session}T11:20:00+05:30", exit_type="TARGET_1_HIT", exit_fill=exit_fill, lot_size=500.0,
               regime_label=regime)
    return row


@pytest.fixture
def store(tmp_path):
    s = IdeaStore(tmp_path / "orchestrator.sqlite3", "LIVE")
    s.initialize()
    return s


def test_only_ideas_whose_entry_rows_were_all_held_are_on_the_track(store):
    inbox(store, "e1", "held", "IDEA", "HELD_BACKTEST")
    inbox(store, "e2", "held", "ACTIVATED", "HELD_BACKTEST")
    inbox(store, "e3", "mixed", "IDEA", "HELD_BACKTEST")
    inbox(store, "e4", "mixed", "ACTIVATED", "LAPSED")          # reached the queue: released, not held
    inbox(store, "e5", "watch", "WATCHLIST", "HELD_BACKTEST", category="WATCHLIST")   # not an entry row
    found = ht.held_ideas(store, ["held", "mixed", "watch", "none"])
    assert set(found) == {"held"}
    assert found["held"]["event_id"] == "e1" and found["held"]["code"] == "UNPROVEN_FAMILY"
    assert found["held"]["modelled"]["expectancy"] == -288.07 and found["held"]["modelled"]["source"] == "OLDER_VERSION:PEER"


def test_fills_are_the_recorded_ask_at_the_trigger_and_the_bid_at_the_exit():
    tape = Tape({"HAVELLS26NOV1030PE": [(f"{DAY}T05:15:10+00:00", 37.2, 37.8),     # 10:45:10 IST: the trigger
                                        (f"{DAY}T05:50:20+00:00", 44.1, 45.3)]})   # 11:20:20 IST: the exit
    row = ht.held_row(held_ledger_row(exit_fill=45.0), {"event_id": "e1", "modelled": {}}, tape, COSTS, 2.0)
    assert (row["entry_fill"], row["entry_fill_basis"]) == (37.8, "TAPE")
    assert (row["exit_fill"], row["exit_fill_basis"]) == (44.1, "TAPE"), "the candle price 45.0 is not tradable"
    assert row["gross_rupees_1_lot"] == round((44.1 - 37.8) * 500, 2)
    assert row["net_rupees_1_lot"] == round(row["gross_rupees_1_lot"] - row["costs_rupees_1_lot"], 2)
    assert row["stressed_net_rupees_1_lot"] < row["net_rupees_1_lot"]
    assert row["track"] == "HELD" and row["regime_label"] == "TREND_DOWN"


def test_without_a_tape_the_row_says_fallback_and_candle():
    row = ht.held_row(held_ledger_row(), {"modelled": {}}, None, COSTS, 2.0)
    assert row["entry_fill_basis"] == "FALLBACK" and row["exit_fill_basis"] == "CANDLE"
    assert row["cost_basis"] == "costs.yaml entry fallback, exit candle"
    stale = Tape({"HAVELLS26NOV1030PE": [(f"{DAY}T04:00:00+00:00", 30.0, 30.5)]})   # 75 min before the trigger
    assert ht.held_row(held_ledger_row(), {"modelled": {}}, stale, COSTS, 2.0)["entry_fill_basis"] == "FALLBACK"


def test_one_strong_day_never_passes_the_promotion_bars():
    rows = [ht.held_row(held_ledger_row(f"h{i}", exit_fill=60.0), {"modelled": {"expectancy": 300.0}}, None, COSTS, 2.0)
            for i in range(60)]
    cell = ht.score(rows, RULE)["cells"][0]
    assert cell["net_rupees_1_lot_total"] > 0 and cell["sessions"] == 1
    assert cell["checks"]["forward_sessions"]["status"] == "FAIL" and cell["checks"]["session_t"]["status"] == "UNKNOWN"
    assert cell["verdict"] == "HELD" and cell["promotion"].startswith("stays held: 1 of 30")


def test_the_checks_pass_only_with_enough_sessions_t_stress_and_the_modelled_sign():
    start = date(2026, 6, 1)
    rows = []
    for i in range(30):
        day = (start + timedelta(days=i)).isoformat()
        exit_fill = 46.0 + (i % 3)          # winning sessions with some spread
        rows.append(ht.held_row(held_ledger_row(f"h{i}", session=day, exit_fill=exit_fill),
                                {"modelled": {"expectancy": 120.0}}, None, COSTS, 2.0))
    cell = ht.score(rows, RULE)["cells"][0]
    assert {k: v["status"] for k, v in cell["checks"].items()} == {
        "forward_sessions": "PASS", "session_t": "PASS", "stressed_expectancy": "PASS", "modelled_agrees": "PASS"}
    assert cell["verdict"] == "HELD" and "manual decision" in cell["promotion"]   # never released by the track
    against = [dict(r, modelled_expectancy=-288.07) for r in rows]
    assert ht.score(against, RULE)["cells"][0]["checks"]["modelled_agrees"]["status"] == "FAIL"


def test_cells_split_by_family_and_market_type():
    rows = [ht.held_row(held_ledger_row("a", regime="TREND_DOWN"), {"modelled": {}}, None, COSTS, 2.0),
            ht.held_row(held_ledger_row("b", regime="RANGE"), {"modelled": {}}, None, COSTS, 2.0)]
    assert [(c["family"], c["market_type"]) for c in ht.score(rows, RULE)["cells"]] == [
        ("STAGED_BREAKDOWN", "RANGE"), ("STAGED_BREAKDOWN", "TREND_DOWN")]


def test_the_paper_ledger_run_writes_the_held_track_and_the_api_serves_it(store, tmp_path, monkeypatch):
    inbox(store, "e1", "h1", "ACTIVATED", "HELD_BACKTEST")
    inbox(store, "e2", "r1", "ACTIVATED", "LAPSED")
    rows = [held_ledger_row("h1"), held_ledger_row("r1")]
    monkeypatch.setattr(pl, "_build", lambda *a, **k: (rows, None, {"status": "UNAVAILABLE"}))
    ledger = pl.PaperLedger(pl.ledger_path(tmp_path / "orchestrator.sqlite3"))
    out = pl.run(store, ledger, date.fromisoformat(DAY), COSTS, refresh_open=False)
    assert out[-1]["held_rows"] == 1
    from ideas.paper_ledger_router import build_router
    app = FastAPI()
    app.include_router(build_router(tmp_path / "orchestrator.sqlite3", ledger))
    client = TestClient(app)
    body = client.get("/api/ideas/paper-ledger", params={"kind": "HELD"}).json()
    assert body["status"] == "OK" and body["track"] == "HELD" and body["counterfactual"] is True
    assert body["cells"][0]["ideas"] == 1 and body["promotion_rule"] == RULE
    session = client.get(f"/api/ideas/paper-ledger/sessions/{DAY}", params={"kind": "HELD"}).json()
    assert [r["idea_id"] for r in session["items"]] == ["h1"]
    live = client.get("/api/ideas/paper-ledger").json()
    assert "track" not in live   # the LIVE scores are never mixed with the HELD track


def test_the_report_cli_reads_a_ledger_copy_without_writing(store, tmp_path, monkeypatch):
    inbox(store, "e1", "h1", "ACTIVATED", "HELD_BACKTEST")
    ledger = pl.PaperLedger(pl.ledger_path(tmp_path / "orchestrator.sqlite3"))
    pl.write_session(ledger, DAY, [held_ledger_row("h1")], None, None)
    out = tmp_path / "held.json"
    assert ht.main(["--session", DAY, "--db", str(tmp_path / "orchestrator.sqlite3"), "--tapes", str(tmp_path / "none"),
                    "--no-write", "--json", str(out)]) == 0
    body = json.loads(out.read_text(encoding="utf-8"))
    assert [r["idea_id"] for r in body["rows"]] == ["h1"] and body["total"]["ideas"] == 1
    with ledger.read() as conn:
        assert conn.execute("SELECT name FROM sqlite_master WHERE name='paper_held_track'").fetchone() is None


def test_a_held_track_failure_is_reported_never_hidden(store, tmp_path, monkeypatch):
    monkeypatch.setattr(pl, "_build", lambda *a, **k: ([held_ledger_row("h1")], None, {"status": "UNAVAILABLE"}))

    def boom(*a, **k):
        raise RuntimeError("x")
    monkeypatch.setattr(ht, "run_session", boom)
    ledger = pl.PaperLedger(tmp_path / "l.sqlite3")
    out = pl.run(store, ledger, date.fromisoformat(DAY), COSTS, refresh_open=False)
    assert out[-1]["held_rows"] is None and out[-1]["held_error"] == "RuntimeError"
    assert out[-1]["rows"] == 1   # the LIVE ledger was still written


def test_the_promotion_rule_is_the_owner_settled_bars():
    assert RULE == {"min_regime_sessions": 30, "min_session_t": 2.0}
    assert ht.stress_multiplier() == 2.0

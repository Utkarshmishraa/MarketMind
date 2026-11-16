"""Owner 16 Nov 2026: the multi-leg certification path on the Ideas side. A Strategy idea is takeable ONLY with the owner's
approval of a certified family; the Ideas row says the paper record in plain words; the after-close paper record follows
every shown Strategy idea on its recorded quotes into the paper ledger's file. Fixed clock, fixture tape, SIMULATED.

Old behaviour: attach() hard-set takeable False with no certification, the row had no certification words and there was
no paper record of multi-leg ideas (paper_multileg did not exist)."""
from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import date, datetime

from ideas import desk_view_kinds, paper_multileg
from ideas.ideas.strategy_ideas import card as card_mod, propose as pp
from ideas.paper_ledger import PaperLedger
from shared.session import IST

DAY = date(2026, 11, 16)
WORDS = "Paper record: 6 of 20 sessions, 9 trades, net -₹1,240 after costs: not yet certifiable"
PROPOSAL = {"template": "BULL_CALL_DEBIT", "underlying": "NIFTY", "direction": "bull", "state": "PROPOSED",
            "expiry": "2026-11-24", "spot": 25000.0, "iv": 0.14, "net": "DEBIT", "net_rupees": 3900.0,
            "max_loss": 3900.0, "max_profit": 9100.0, "breakevens": [25060.0], "priced_at": None,
            "legs": [{"side": "BUY", "type": "CE", "strike": 25000.0, "lots": 1.0, "lot_size": 65, "price": 100.0,
                      "tradingsymbol": "NIFTY26NOV25000CE", "exchange": "NFO"},
                     {"side": "SELL", "type": "CE", "strike": 25200.0, "lots": 1.0, "lot_size": 65, "price": 40.0,
                      "tradingsymbol": "NIFTY26NOV25200CE", "exchange": "NFO"}]}


def attached(cert=None):
    return pp.attach(PROPOSAL, margin={"state": "ok", "final": 40000.0}, room=None, free_cash=None, events=None,
                     research=None, share=1.0, certification=cert)


def test_never_takeable_without_the_owner_approval_record():
    assert attached()["takeable"] is False
    assert attached({"state": "CERTIFIABLE", "words": "Certifiable", "takeable": False})["takeable"] is False
    # a takeable flag without the TAKEABLE state (the approval) is refused
    assert attached({"state": "PAPER_RECORD", "words": WORDS, "takeable": True})["takeable"] is False
    assert attached({"state": "TAKEABLE", "words": "Certified and approved by you: takeable", "takeable": True})[
        "takeable"] is True


def test_the_row_says_the_paper_record_in_plain_words():
    idea = attached({"state": "PAPER_RECORD", "words": WORDS, "takeable": False})
    c = card_mod.card(idea)
    assert c["status"] == "Paper record"
    assert any(line.startswith("Certification: Paper record: 6 of 20 sessions") for line in c["lines"])
    assert c["lines"][-1].startswith("Not takeable yet")
    alert = {"alert_detail": {"idea": idea, "card": c}}
    facts = {f["name"]: f["value"] for f in desk_view_kinds.strategy_facts(alert, c, lambda x, *_a: x)[0]}
    assert facts["Certification"] == WORDS
    assert desk_view_kinds.certification_words({}) == "Not certified: no paper record yet"
    ok = attached({"state": "TAKEABLE", "words": "Certified and approved by you: takeable", "takeable": True})
    assert card_mod.card(ok)["status"] == "Certified, takeable"


class Store:
    """The trading store's alert table and day candles, as paper_multileg reads them."""

    def __init__(self, path):
        self.path = path
        with sqlite3.connect(path) as conn:
            conn.execute("CREATE TABLE alerts (alert_id TEXT, kind TEXT, session TEXT, first_fired_at TEXT, "
                         "fired_at TEXT, detail_json TEXT)")
            idea = {**PROPOSAL, "priced_at": datetime(2026, 11, 16, 10, 0, tzinfo=IST).isoformat(),
                    "margin": {"state": "ok", "final": 40000.0}}
            conn.execute("INSERT INTO alerts VALUES ('a1', 'STRATEGY_IDEA', ?, ?, ?, ?)",
                         (DAY.isoformat(), idea["priced_at"], idea["priced_at"], json.dumps({"idea": idea})))

    @contextmanager
    def connect(self):
        conn = sqlite3.connect(self.path)
        try:
            yield conn
        finally:
            conn.close()

    def daily_bars_since(self, _symbols, _since):
        return {}


def tape(root, rows):
    folder = root / DAY.isoformat()
    folder.mkdir(parents=True)
    lines = []
    for sym, h, m, s, bid, ask in rows:
        at = datetime(2026, 11, 16, h, m, s, tzinfo=IST)
        lines.append(json.dumps({"r": at.isoformat(), "q": {"tradingsymbol": sym, "depth": {
            "buy": [[bid, 650, 1]], "sell": [[ask, 650, 1]]}}}) + "\n")
    (folder / "option_quotes.ndjson").write_text("".join(lines), encoding="utf-8")
    return root


def test_the_after_close_paper_record_follows_each_shown_idea_into_the_ledger_file(tmp_path, monkeypatch):
    monkeypatch.delenv("MIA_BACKTEST_DATA_DIR", raising=False)
    roots = tape(tmp_path / "tapes", [("NIFTY26NOV25000CE", 9, 59, 50, 99.0, 100.0),
                                      ("NIFTY26NOV25200CE", 9, 59, 55, 40.0, 41.0),
                                      ("NIFTY26NOV25000CE", 15, 39, 40, 200.0, 201.0),
                                      ("NIFTY26NOV25200CE", 15, 39, 45, 59.0, 60.0)])
    ledger = PaperLedger(tmp_path / "paper-ledger.sqlite3")
    now = datetime(2026, 11, 16, 18, 0, tzinfo=IST)
    out = paper_multileg.run(Store(tmp_path / "trading.sqlite3"), ledger, DAY, [roots], now=now)
    assert out["rows"] == 1 and out["closed"] == 1 and out["report"] is None
    with ledger.connect() as conn:
        row = dict(zip(paper_multileg.COLUMNS, conn.execute(
            f"SELECT {', '.join(paper_multileg.COLUMNS)} FROM paper_multileg").fetchone()))
    assert row["status"] == "CLOSED" and row["outcome"] == "TARGET" and row["provenance"] == "LIVE"
    assert row["net_stress"] < row["net"] < row["gross"]
    # a closed row is never walked again
    again = paper_multileg.run(Store(tmp_path / "trading2.sqlite3"), ledger, DAY, [roots], now=now)
    assert again["rows"] == 0


def test_the_live_pass_reads_takeable_only_from_the_report_it_never_imports_backtest(tmp_path):
    from ideas.ideas.strategy_ideas import live
    assert live.certification_reader(None)("IRON_CONDOR", "NIFTY")["takeable"] is False
    path = tmp_path / live.CERTIFICATION
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"cells": {
        "IRON_CONDOR|NIFTY": {"state": "TAKEABLE", "takeable": True, "words": "Certified and approved by you: takeable"},
        "IRON_CONDOR|BANKNIFTY": {"state": "CERTIFIABLE", "takeable": True, "words": "Certifiable"}}}), encoding="utf-8")
    read = live.certification_reader(tmp_path)
    assert read("IRON_CONDOR", "NIFTY")["takeable"] is True
    assert read("IRON_CONDOR", "BANKNIFTY")["takeable"] is False      # a takeable flag without the approval state
    assert read("LONG_STRADDLE", "NIFTY")["words"] == "Not certified: no paper record yet"

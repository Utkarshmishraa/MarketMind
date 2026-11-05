"""T-2740 (in-app timing 3-5 Nov: GET /api/ideas/paper-ledger 510-874 ms against 500 ms; 310 ms alone off-market).

Root cause: every read loaded every ledger row and scored every cell again (bootstrap intervals included), although
the ledger file is written only by the nightly paper_ledger job. The scored body is now kept per kind and IST day until
the ledger file or its write-ahead log changes. Fails on the old code: the score count grows with every read. SIMULATED
ledger, no network."""
from __future__ import annotations

from option_charges import load_costs

from ideas import paper_ledger as pl
from ideas import paper_scores as ps
from ideas.tests.test_paper_ledger import session
from ideas.tests.test_paper_ledger_api import client
from ideas.tests.test_t236_session_outcomes import DAY


def test_repeat_reads_are_scored_once_until_the_ledger_is_written(tmp_path, monkeypatch):
    s = session(tmp_path)
    ledger = pl.PaperLedger(tmp_path / "ledger.sqlite3")
    pl.run(s, ledger, DAY, load_costs(), tape_roots=[])
    calls = []
    real = ps.scores_view
    monkeypatch.setattr(ps, "scores_view", lambda store: calls.append(1) or real(store))
    api = client(ledger)
    first = api.get("/api/ideas/paper-ledger").json()
    for _ in range(5):
        assert api.get("/api/ideas/paper-ledger").json() == first
    assert len(calls) == 1                                   # old code: 6 scorings
    assert api.get("/api/ideas/paper-ledger?kind=REPLAY").status_code == 200 and len(calls) == 1   # its own kind
    pl.run(s, ledger, DAY, load_costs(), tape_roots=[])      # the nightly job writes the ledger again
    api.get("/api/ideas/paper-ledger")
    assert len(calls) == 2


def test_a_ledger_that_appears_later_is_read_at_once(tmp_path, monkeypatch):
    ledger = pl.PaperLedger(tmp_path / "later" / "ledger.sqlite3")
    api = client(ledger)
    assert api.get("/api/ideas/paper-ledger").json()["status"] == "UNAVAILABLE"
    pl.run(session(tmp_path), ledger, DAY, load_costs(), tape_roots=[])
    assert api.get("/api/ideas/paper-ledger").json()["status"] == "OK"

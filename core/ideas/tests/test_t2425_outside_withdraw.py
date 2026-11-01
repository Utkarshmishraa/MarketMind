"""T-2425: an outside call pasted by mistake is WITHDRAWN: one append-only mark, never a delete.

Old code: the WITHDRAWN mark took the call off the watchlist and out of the monthly view only; the nightly paper run
still followed it and the weekly comparison still scored it under its source. Now a withdrawn call is not followed,
is left out of every score and stays listed, labelled, with its history. SIMULATED fixtures with a fixed clock; no
Kite, no network, no orders."""
from __future__ import annotations

import sqlite3

import pytest

from ideas import clock as clk
from ideas import outside_calls as oc
from ideas import paper_ledger as pl
from ideas.tests.test_t2435_outside_watchlist import ROWS, SESSION, env, save  # noqa: F401 (fixture)


def _run(db, ledger, seen):
    contract = {**ROWS[0], "expiry": "2026-11-03", "tradingsymbol": ROWS[0]["symbol"]}

    def contracts(call, day):
        seen.append(call["contract"])
        return contract
    return oc.run(db, ledger, SESSION.date(), None, contracts=contracts, bars_of=lambda *a: [], quote_near=lambda *a: None)


def test_a_withdrawn_call_is_not_followed_scored_or_deleted(env):  # noqa: F811
    db, _ = env
    keep, wrong = save(db), save(db, source="Telegram")
    oc.mark(db, wrong["call_id"], {"mark": "WITHDRAWN", "note": "pasted the wrong strike"})
    ledger = pl.PaperLedger(pl.ledger_path(db))
    seen: list = []
    out = _run(db, ledger, seen)
    assert out["tracked"] == 1 and len(seen) == 1                    # old code: 2 (the withdrawn call was followed)
    assert set(oc.tracked(ledger)) == {keep["call_id"]}
    with clk.use(clk.ManualClock(SESSION)):
        view = oc.compare_view(db, ledger, weeks=1)
    by_id = {c["call_id"]: c for c in view["calls"]}
    assert set(by_id) == {keep["call_id"], wrong["call_id"]}          # still listed: history is never deleted
    assert by_id[wrong["call_id"]]["withdrawn"] is True and by_id[wrong["call_id"]]["waiting"] == oc.WITHDRAWN_NOTE
    assert by_id[keep["call_id"]]["withdrawn"] is False
    assert [s["source"] for s in view["sources"]] == ["Liquide"]      # the withdrawn Telegram call scores nothing
    marks = oc.CallStore(oc.calls_path(db)).marks()[wrong["call_id"]]
    assert [m["mark"] for m in marks] == ["WATCHING", "WITHDRAWN"] and marks[-1]["note"] == "pasted the wrong strike"
    with pytest.raises(oc.CallError) as again:
        oc.mark(db, wrong["call_id"], {"mark": "WATCHING"})
    assert again.value.status == 409
    conn = sqlite3.connect(oc.calls_path(db))
    with pytest.raises(sqlite3.DatabaseError):
        conn.execute("DELETE FROM outside_calls")
    conn.close()


def test_a_call_already_followed_keeps_its_row_but_leaves_the_scores_once_withdrawn(env):  # noqa: F811
    db, _ = env
    call = save(db)
    ledger = pl.PaperLedger(pl.ledger_path(db))
    _run(db, ledger, [])
    assert call["call_id"] in oc.tracked(ledger)
    with clk.use(clk.ManualClock(SESSION)):
        assert [s["source"] for s in oc.compare_view(db, ledger, weeks=1)["sources"]] == ["Liquide"]
    oc.mark(db, call["call_id"], {"mark": "WITHDRAWN"})
    assert _run(db, ledger, [])["tracked"] == 0
    assert call["call_id"] in oc.tracked(ledger)                     # the stored row is kept
    with clk.use(clk.ManualClock(SESSION)):
        view = oc.compare_view(db, ledger, weeks=1)
    assert view["sources"] == [] and view["calls"][0]["result"] is not None and view["calls"][0]["withdrawn"] is True

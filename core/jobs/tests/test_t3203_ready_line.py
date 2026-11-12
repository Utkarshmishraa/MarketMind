"""T-3203 (owner 7 Nov 2026): one morning "ready" line on the after-close chain's summary: what changed overnight
(priority list promotions and drops, confidence moves, the lane scorecard's headline) and what waits for the owner's
approval (research-loop candidates, a lane challenger). Files of a fixed night in a temp folder, a fixed clock. Fails
on the old code: the summary had no ready line and nothing compared one night with the one before."""
from __future__ import annotations

import json
import re
from datetime import date, datetime, time

from backtest.research import challenger, overnight
from jobs import chain
from jobs.jobs import IST
from jobs.runner import SUCCESS
from jobs.tests.test_batch_scheduler import job, settings_for

THU, FRI = date(2026, 11, 12), date(2026, 11, 13)


def night(session=FRI.isoformat(), listed=("MY_EMA_9_20_30_BREAKOUT", "INTRADAY_BREAKOUT"), bands=None,
          candidates=2, verdict=challenger.BEATS):
    return {"session": session, "priority": {"session": session, "listed": list(listed)},
            "confidence": {"as_of": session, "bands": bands if bands is not None else {"a": [35, 45], "b": [20, 30]}},
            "scorecard": {"alerts": 66, "t1": 24, "stopped": 31, "open": 0, "stress": -70548.0},
            "research_candidates": candidates, "challenger": {"verdict": verdict, "words": "x"}}


def test_the_line_says_promotions_drops_confidence_moves_the_scorecard_and_what_waits():
    before = night(THU.isoformat(), listed=("INTRADAY_BREAKOUT", "STAGED_BREAKOUT"),
                   bands={"a": [30, 40], "b": [20, 30], "c": [10, 20]})
    now = night(bands={"a": [35, 45], "b": [20, 30], "c": [5, 15], "d": [40, 50]})
    line = overnight.line(now, before)
    assert line.startswith("Overnight: priority list promoted My ema 9 20 30 breakout; dropped staged breakout")
    assert "confidence moved for 3 alert groups (1 up, 1 down, 1 new)" in line
    assert "lane: 66 alerts, 24 hit target, 31 stopped, 0 open, -₹70,548 under stress" in line
    assert line.endswith("Waiting for your approval: 2 research changes, 1 lane challenger.")
    assert not re.search(r"\bT-\d+", line) and len(line) < 320                 # plain words, short, no ticket numbers


def test_a_quiet_night_says_nothing_changed_and_nothing_waits():
    same = night(candidates=0, verdict=challenger.HOLDS)
    line = overnight.line(same, {**same, "session": THU.isoformat()})
    assert "priority list unchanged (2 listed)" in line and "confidence unchanged" in line
    assert line.endswith("Nothing waits for your approval.")


def test_an_output_the_night_did_not_rebuild_is_said_never_guessed():
    stale = {**night(), "priority": {"session": THU.isoformat(), "listed": []},
             "confidence": {"as_of": THU.isoformat(), "bands": {}}, "scorecard": None,
             "research_candidates": None, "challenger": None}
    line = overnight.line(stale, night(THU.isoformat()))
    assert "priority list not rebuilt" in line and "confidence not refreshed" in line and "no lane scorecard" in line
    assert line.endswith("Nothing waits for your approval.")


def test_the_snapshot_reads_the_nights_own_files(tmp_path):
    cards, ledger_dir = tmp_path / "scorecards", tmp_path / "jobs"
    cards.mkdir()
    ledger_dir.mkdir()
    s = FRI.isoformat()
    (cards / "priority.json").write_text(json.dumps({"session": s, "listed": [{"family": "INTRADAY_BREAKOUT"}]}))
    (cards / f"{s}.json").write_text(json.dumps({"totals": {"alerts": 5, "t1": 2, "stopped": 3, "open": 0,
                                                            "stress": {"net": -120.5}}}))
    (ledger_dir / overnight.CONFIDENCE_FILE).write_text(json.dumps(
        {"as_of": s, "buckets": {"a": {"enough": True, "band": [35, 45]}, "b": {"enough": False, "band": [0, 90]}}}))
    challenger.write({"session": s, "verdict": challenger.BEATS, "challenger": {"words": "router + premium"}}, cards)
    ledger = ledger_dir / "paper_ledger.sqlite3"
    from shared.observability.sqlite_pool import pooled_connection
    with pooled_connection(ledger) as conn:
        conn.execute("CREATE TABLE research_loop (session TEXT PRIMARY KEY, built_at TEXT NOT NULL, body_json TEXT NOT NULL)")
        conn.execute("INSERT INTO research_loop VALUES (?, ?, ?)", (s, "x", json.dumps({"candidates": [{}, {}, {}]})))
    snap = overnight.snapshot(s, cards, ledger)
    assert snap["priority"] == {"session": s, "listed": ["INTRADAY_BREAKOUT"]}
    assert snap["confidence"] == {"as_of": s, "bands": {"a": [35, 45]}}       # only buckets with the sample
    assert snap["scorecard"]["stress"] == -120.5 and snap["research_candidates"] == 3
    assert snap["challenger"]["verdict"] == challenger.BEATS


def _rec(day, minutes=1):
    a = datetime.combine(day, time(16, 0), IST)
    return {"status": SUCCESS, "started_at": a.isoformat(), "finished_at": a.replace(minute=minutes).isoformat()}


def test_the_chain_summary_carries_the_ready_line_against_the_previous_nights_summary(tmp_path):
    s = settings_for(tmp_path, [job("a"), job(chain.SUMMARY_JOB, "jobs.chain")])
    state = {"jobs": {"a": {THU.isoformat(): _rec(THU), FRI.isoformat(): _rec(FRI)}}}
    chain.write(s, chain.summarize(s, state, THU, datetime.combine(THU, time(18, 0), IST),
                                   night(THU.isoformat(), listed=("INTRADAY_BREAKOUT",))))
    previous = chain.previous_overnight(s, FRI)
    assert previous["session"] == THU.isoformat()
    summary = chain.summarize(s, state, FRI, datetime.combine(FRI, time(18, 0), IST), night(), previous)
    assert summary["ready_line"].startswith("Overnight: priority list promoted My ema 9 20 30 breakout")
    assert summary["overnight"]["session"] == FRI.isoformat()                   # kept for the next night
    assert chain.summarize(s, state, FRI, datetime.combine(FRI, time(18, 0), IST))["ready_line"] is None

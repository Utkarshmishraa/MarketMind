"""T-4012 item 2 (19 Nov 2026 scorecard: 57 % of lane decisions refused or missed, none with levels): a refusal that had a
quote keeps the setup's levels and is stored as a silent PAPER idea the paper ledger scores under its own provenance
(REFUSED_PAPER: in no live total), labelled "Refused (paper)" with its reason; a refusal with no quote keeps its setup
facts in the lane log and is not scored. Fixed instants, mocked bars and quotes; every price is SIMULATED."""
from __future__ import annotations

import asyncio
import json
from dataclasses import replace
from datetime import timedelta

import pytest

from ideas import paper_scores, session_outcomes
from ideas.ideas import paper_only
from ideas.ideas.option_lane import record, runner
from ideas.ideas.store import IdeaStore
from ideas.tests import test_option_lane_runner as base

OPENED = base.OPENED


@pytest.fixture
def store(tmp_path):
    s = IdeaStore(tmp_path / "orchestrator.sqlite3", "LIVE")
    s.initialize()
    return s


def _wide(c, now):   # a 4 % half-spread: the spread check refuses it, the quote still has an ask
    return base._good(c, now, bid=24.0, ask=26.0)


def _setup(store) -> dict:
    (row,) = base._rows(store, "SELECT levels_json FROM option_lane_log")
    return json.loads(row["levels_json"])


def test_a_spread_refusal_keeps_its_levels_and_is_a_silent_refused_paper_idea(store):
    lane = base.Lane(store, _wide)
    (result,) = base._run(lane, 10)
    assert result.state == "REFUSED" and result.check["failed_check"] == "spread"
    levels = _setup(store)
    setup = levels["setup"]
    assert setup["priced"] is True and setup["failed_check"] == "spread" and setup["family"] == "INTRADAY_BREAKOUT"
    assert setup["contract"]["tradingsymbol"] == "RELIANCE26NOV1520CE" and setup["at_refusal"]["ask"] == 26.0
    assert setup["signal_candle_close"] == (OPENED + timedelta(minutes=10)).isoformat() and setup["level"] == 1500.0
    priced = setup["levels"]   # priced like an alert; the refusal itself still has no entry, stop or targets
    assert priced["stop"] < priced["entry"] < priced["targets"][0] and levels["entry"] is None and levels["stop"] is None
    (idea,) = base._rows(store, "SELECT * FROM ideas")
    (log,) = base._rows(store, "SELECT * FROM option_lane_log")
    assert log["state"] == "REFUSED" and log["idea_id"] == idea["idea_id"]   # the lane's own walk follows it
    assert store.own_levels_open(before=base.DAY)[0]["idea_id"] == idea["idea_id"]
    # no alert, no sound, no Ready row: the one inbox row is still the information "Not alerted" row, without a price
    inbox = base._rows(store, "SELECT status, title, payload_json FROM notification_inbox WHERE category = 'OPTION_IDEA'")
    assert len(inbox) == 1 and inbox[0]["status"] == "ALERT_ONLY" and "entry" not in inbox[0]["title"]
    # owner 12 Dec 2026: a refused option of a stock still tells the stock's cash plan, one watch notice
    assert len(base._rows(store, "SELECT * FROM notification_inbox WHERE category = 'STOCK_IDEA'")) == 1
    assert json.loads(inbox[0]["payload_json"])["price"] is None
    assert base._rows(store, "SELECT * FROM alert_lifecycle") == []


def test_the_idea_is_labelled_refused_paper_with_its_reason_and_has_its_own_provenance(store):
    base._run(base.Lane(store, _wide), 10)
    (item,) = store.ideas(limit=10, events="full")
    assert paper_only.refused_paper(item) and paper_only.lane_paper(item) and paper_only.applies(item)
    stamped = paper_only.stamp(item)["paper_only"]
    assert stamped["label"] == "Refused (paper)" and stamped["reason"].startswith("Refused (paper): Not alerted: spread 4%")
    assert session_outcomes.provenance(item, "LIVE", None) == session_outcomes.REFUSED_PAPER
    assert session_outcomes.refused_of(item) == {"refused_check": "spread",
                                                 "refused_reason": "Not alerted: spread 4% (max 1%)"}
    base._run(base.Lane(store, base._good), 11)   # the same trigger is never decided again
    assert len(store.ideas(limit=10, events="full")) == 1


def test_a_sent_alert_is_live_and_has_no_refusal_fields(store):
    base._run(base.Lane(store, base._good), 10)
    (item,) = store.ideas(limit=10, events="full")
    assert not paper_only.refused_paper(item)
    assert session_outcomes.provenance(item, "LIVE", None) == session_outcomes.LIVE
    assert session_outcomes.refused_of(item) == {"refused_check": None, "refused_reason": None}


def _paper_only(lane, at):
    return replace(lane.deps(at), paper_families=lambda: frozenset({"INTRADAY_BREAKOUT"}))


def test_a_paper_only_family_is_recorded_silent_and_its_refused_setup_stays_a_refused_paper_row(store):
    """Both designs together: a paper-only family's passing setup is a silent PAPER row (no alert fact); its refused setup
    is a refused-paper row, never an alert, never in a live total."""
    at = OPENED + timedelta(minutes=10, seconds=2)
    (passed,) = asyncio.run(runner.run_bar_close(at, _paper_only(base.Lane(store, base._good), at)))
    assert passed.state == "PAPER"
    (idea,) = store.ideas(limit=10, events="full")
    assert paper_only.lane_paper(idea) and not paper_only.refused_paper(idea)
    assert session_outcomes.provenance(idea, "LIVE", None) == session_outcomes.LIVE   # a paper-mode row, as before
    # no option alert; the stock's own watch notice (owner 12 Dec 2026) is the one row, and it is no buy call
    assert base._rows(store, "SELECT * FROM alert_lifecycle") == []
    assert {a["kind"] for a in base._rows(store, "SELECT kind FROM alerts")} <= {"STOCK_WATCH"}


def test_a_paper_only_familys_refused_setup_is_a_refused_paper_row_with_no_alert(store):
    at = OPENED + timedelta(minutes=10, seconds=2)
    (refused,) = asyncio.run(runner.run_bar_close(at, _paper_only(base.Lane(store, _wide), at)))
    assert refused.state == "REFUSED" and refused.check["failed_check"] == "spread"
    (idea,) = store.ideas(limit=10, events="full")
    assert paper_only.refused_paper(idea) and session_outcomes.provenance(idea, "LIVE", None) == session_outcomes.REFUSED_PAPER
    assert {(a["kind"], a["severity"]) for a in base._rows(store, "SELECT kind, severity FROM alerts")} == {("NOT_OFFERED", "info"), ("STOCK_WATCH", "action")}


def test_a_replay_sandbox_store_keeps_the_setup_facts_but_opens_no_idea(store):
    store.desk_confirms = False   # run_day marks its sandbox copy of the live store so
    base._run(base.Lane(store, _wide), 10)
    assert _setup(store)["setup"]["priced"] is True and base._rows(store, "SELECT * FROM ideas") == []


def test_a_refusal_without_a_quote_keeps_its_setup_facts_but_is_not_scored(store):
    """The quote never read (a stale quote, read again until the budget is spent): no ask, so no levels and no idea; the
    lane log row still says what the setup was, so it can be priced later from the tape."""
    lane = base.Lane(store, lambda c, now: base._good(c, now, age_s=40.0))
    at, waited = OPENED + timedelta(minutes=10, seconds=2), []
    (result,) = asyncio.run(runner.run_bar_close(at, base._rereading(lane, at, waited)))
    assert result.state == "REFUSED" and result.check["failed_check"] == "price"
    setup = _setup(store)["setup"]
    assert setup["priced"] is False and "levels" not in setup and setup["failed_check"] == "price"
    assert setup["contract"]["tradingsymbol"] == "RELIANCE26NOV1520CE" and setup["family"] == "INTRADAY_BREAKOUT"
    assert base._rows(store, "SELECT * FROM ideas") == []


def test_a_refusal_by_the_list_or_the_cap_keeps_the_levels_the_alert_would_have_had(store):
    """The runner clears an alert's levels when the list is full or the cap is reached; ``was`` carries them to ``mark``."""
    from ideas.ideas.option_lane import check, fire, refused_paper
    at = OPENED + timedelta(minutes=10, seconds=5)
    trigger = fire.Trigger("t", "RELIANCE", "CE", "INTRADAY_BREAKOUT", "watchlist", 1500.0, at - timedelta(seconds=5),
                           1505.0, 1500.0, "x")
    alert = record.Decision(trigger, "ALERTED", "Alert sent", at, 0.0, contract=base.CHAIN[0], entry=25.25, stop=20.0,
                            targets=(30.5,))
    was = refused_paper.levels_of(alert)
    assert was == {"entry": 25.25, "stop": 20.0, "targets": [30.5], "stop_note": None}
    capped = replace(alert, state="REFUSED", words="Not alerted: 3 alerts are open", entry=None, stop=None, targets=(),
                     verdict=check.Verdict(False, check.OPEN_CAP, True, "Not alerted: 3 alerts are open", {}))
    marked = refused_paper.mark(capped, {}, {"slippage_ticks": 1}, was)
    assert marked.refused_paper["levels"] == {"entry": 25.25, "stop": 20.0, "targets": [30.5]}
    assert marked.entry is None and marked.stop is None and marked.targets == ()
    assert marked.refused_paper["priced"] is True and marked.refused_paper["failed_check"] == "open_cap"
    # a sent alert, a retry and a duplicate are never marked
    assert refused_paper.mark(alert, {}, {"slippage_ticks": 1}) is alert
    assert refused_paper.mark(replace(capped, state="RETRY"), {}, {"slippage_ticks": 1}) .refused_paper is None


def test_the_ledger_summary_counts_refused_paper_rows_by_the_check_that_refused_them_and_never_as_live():
    rows = [{"provenance": "REFUSED_PAPER", "refused_check": "spread", "status": "CLOSED", "outcome": "T1_BEFORE_STOP",
             "net_r": 0.8, "net_rupees_1_lot": 1000.0, "session": "2026-11-17", "family": "F", "rule_version": "v",
             "gate_verdict": "NONE"},
            {"provenance": "REFUSED_PAPER", "refused_check": "spread", "status": "CLOSED", "outcome": "STOP_FIRST",
             "net_r": -1.1, "net_rupees_1_lot": -900.0, "session": "2026-11-17"},
            {"provenance": "REFUSED_PAPER", "refused_check": "oi", "status": "OPEN", "outcome": "OPEN", "session": "2026-11-17"}]
    summary = paper_scores.refused_summary(rows)["by_check"]
    assert summary["spread"] == {"rows": 2, "closed": 2, "t1_before_stop": 1, "stop_first": 1, "priced": 2,
                                 "mean_net_r": -0.15, "net_rupees_1_lot": 100.0}
    assert summary["oi"]["rows"] == 1 and summary["oi"]["closed"] == 0 and summary["oi"]["mean_net_r"] is None
    scored = paper_scores.score(rows)
    assert scored["live_rows"] == 0 and scored["excluded_non_live"] == {"REFUSED_PAPER": 3}
    assert scored["refused_paper"]["by_check"]["spread"]["rows"] == 2


def test_the_paper_ledger_scores_a_refused_setup_under_its_own_provenance_with_its_refusal(store, tmp_path):
    """End to end: a spread refusal on the live store -> the ledger's row has provenance REFUSED_PAPER, the refusing check
    and its words, and the sent alert's totals (provenance LIVE) do not include it. Fails before T-4012: no idea, no row."""
    from ideas import paper_ledger as pl
    from option_charges import load_costs
    base._run(base.Lane(store, _wide), 10)
    ledger = pl.PaperLedger(tmp_path / "ledger.sqlite3")
    pl.run(store, ledger, base.DAY, load_costs(), tape_roots=[])
    with ledger.connect() as conn:
        rows = [dict(r) for r in conn.execute("SELECT * FROM paper_ledger")]
    (row,) = rows
    assert row["provenance"] == "REFUSED_PAPER" and row["refused_check"] == "spread"
    assert row["refused_reason"] == "Not alerted: spread 4% (max 1%)" and row["family"] == "INTRADAY_BREAKOUT"
    assert row["tradingsymbol"] == "RELIANCE26NOV1520CE" and row["card_entry"] is not None and row["stop"] < row["card_entry"]
    scored = paper_scores.score(rows)
    assert scored["live_rows"] == 0 and scored["refused_paper"]["by_check"]["spread"]["rows"] == 1

"""T-2642 (owner mandate Part 8): one provenance vocabulary and one idea-type lifecycle.

Old code: provenance words were spread over ~20 labels ('PAPER / SIMULATED', REAL_OPTION, 'TEST DATA (SIMULATED)', ...)
with no common vocabulary, an option paper row filled without a recorded quote (MODELLED) counted towards the T-2688
paper proof, and no idea type had a lifecycle stage. SIMULATED rows and fixed facts; no Kite, no network, no orders."""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from shared.contracts import provenance as P
from shared.contracts.provenance import Provenance
from ideas.ideas import type_lifecycle as L
from ideas.paper_ledger import COLUMNS
from ideas.paper_scores import type_records
from ideas.tests.proof_fixtures import RULE, with_days

WEB = Path(__file__).resolve().parents[2] / "web" / "lib" / "ui-core" / "provenance.js"
STAGED = ("STAGED_BREAKOUT", "BUY", "OPTION")
CFG = RULE


def test_the_vocabulary_is_exactly_the_six_labels():
    assert P.LABELS == ("REAL LIVE MARKET DATA", "REAL HISTORICAL MARKET DATA", "MODELLED / SYNTHETIC",
                        "HISTORICAL REPLAY", "TEST FIXTURE / DEMO", "LIVE-DATA PAPER OUTCOME")


def _existing_labels() -> list[tuple[str, str]]:
    from ideas import (alert_candidates, alert_review, day_review, paper_ledger,
                       paper_replay, performance, research_loop, test_mode)
    from ideas.backtest_summary import REAL_OPTION
    from shared.observability.provenance import REPLAYED_INTO_LIVE
    labels = [(m.LABEL, "paper") for m in (alert_review, day_review, paper_ledger,
                                           performance)]
    labels += [(m.LABEL, "paper") for m in (alert_candidates, paper_replay, research_loop, test_mode)]
    labels += [(REAL_OPTION, "backtest"), ("MODELLED|5minute", "backtest"), ("MODELLED|minute", "backtest"),
               (REPLAYED_INTO_LIVE, "market"), ("MODELLED_BACKTEST", "paper"), ("PAPER_LIVE", "paper"),
               ("PAPER / SIMULATED (live ideas)", "paper"), ("TEST DATA (SIMULATED)", "market"),
               ("TEST / HISTORICAL REPLAY (SIMULATED)", "market"), ("TEST DATA", "market")]
    # every stored record / ledger provenance in every context it is stored in
    labels += [(raw, "paper") for raw in ("REAL_OPTION", "MODELLED", "EQUITY", "REPLAY", "TEST", "LIVE", "SIMULATED",
                                          "DEMO", "MOCK")]
    labels += [(raw, "backtest") for raw in ("REAL_OPTION", "MODELLED", "EQUITY")]
    labels += [(raw, "market") for raw in ("LIVE", "REPLAY", "DEMO", "SIMULATED")]
    return labels


def test_every_existing_label_maps_onto_the_vocabulary():
    for raw, ctx in _existing_labels():
        assert P.label_of(raw, ctx) in P.LABELS, (raw, ctx)
    assert P.label_of("REAL_OPTION", "backtest") == "REAL HISTORICAL MARKET DATA"
    assert P.label_of("REAL_OPTION", "paper") == "LIVE-DATA PAPER OUTCOME"
    assert P.label_of("LIVE", "market") == "REAL LIVE MARKET DATA"
    assert P.label_of("PAPER / SIMULATED", "paper") == "LIVE-DATA PAPER OUTCOME"
    assert P.label_of("REPLAY / SIMULATED", "paper") == "HISTORICAL REPLAY"
    assert P.label_of("DEMO", "market") == "TEST FIXTURE / DEMO"
    assert P.label_of("MODELLED|5minute", "backtest") == "MODELLED / SYNTHETIC"
    with pytest.raises(KeyError):
        P.of("SOMETHING_NEW", "paper")   # a new label is added to the table, never guessed


def test_the_web_helper_carries_the_same_table():
    text = WEB.read_text(encoding="utf-8")
    labels = dict(re.findall(r"^\s*(\w+): '([^']+)',?$", text.split("export const PROVENANCE =", 1)[1].split("});")[0],
                             re.M))
    assert {k: Provenance[k].value for k in labels} == labels and tuple(labels.values()) == P.LABELS
    any_ = json.loads(re.search(r"const ANY = (\{.*?\});", text, re.S).group(1))
    by_ctx = json.loads(re.search(r"const BY_CONTEXT = (\{.*?\n\});", text, re.S).group(1))
    web = {ctx: {raw: labels[name] for raw, name in {**any_, **by_ctx[ctx]}.items()} for ctx in P.CONTEXTS}
    assert web == P.table()


def test_modelled_never_counts_as_paper_proof():
    assert [p for p in Provenance if P.counts_as_paper_proof(p)] == [Provenance.PAPER_OUTCOME]

    def row(i, basis, kind="OPTION", provenance="LIVE"):
        r = {c: None for c in COLUMNS}
        r.update(idea_id=f"{basis}-{i}", session="2026-11-02", provenance=provenance, family="STAGED_BREAKOUT",
                 side="BUY", kind=kind, status="CLOSED", entry_fill_basis=basis, net_rupees_1_lot=500.0, net_r=0.5)
        return r
    # 40 options filled without a recorded quote (MODELLED) prove nothing; 2 quoted ones are the whole record
    rows = [row(i, "FALLBACK") for i in range(40)] + [row(i, "ALERT_QUOTE") for i in range(2)]
    rows += [row(i, "CANDLE", provenance="REPLAY") for i in range(40)] + [row(0, "FALLBACK", kind="EQUITY")]
    out = type_records(rows)
    assert out[STAGED] == {"n": 2, "mean_net_rupees": 500.0, "mean_net_r": 0.5, "sessions": {"2026-11-02": [500.0] * 2}}
    assert out[("STAGED_BREAKOUT", "BUY", "EQUITY")]["n"] == 1   # equity is priced from real prices
    # so the type is still paper testing, never proven, although 40 modelled ideas were positive
    assert L.stage(STAGED, [_bt("CE")], out, CFG)["state"] == L.PAPER_TESTING


def _bt(side, trades=120, cert="NOT_CERTIFIED", approval=None, family="STAGED_BREAKOUT", expectancy_rs=50.0):
    return {"family": family, "side": side, "trades": trades, "certification": cert, "approval": approval,
            "expectancy_rs": expectancy_rs}


@pytest.mark.parametrize("families,record,state,text", [
    ([], None, L.RESEARCH, "Research: no backtest evidence yet"),
    ([], {"n": 45, "mean_net_rupees": 300.0}, L.RESEARCH,
     "Research: no backtest evidence yet (paper: 45 ideas, ₹300 avg, not counted until backtested)"),
    ([_bt("CE", trades=0)], None, L.RESEARCH, "Research: no backtest evidence yet"),
    ([_bt("PE")], None, L.BACKTESTED, "Backtested: 120 modelled trades; no paper idea yet"),
    ([_bt("CE")], {"n": 23, "mean_net_rupees": -180.0}, L.PAPER_TESTING, "Paper testing: 23 of 30 ideas, −₹180 avg"),
    ([_bt("CE")], {"n": 29, "mean_net_rupees": 900.0}, L.PAPER_TESTING, "Paper testing: 29 of 30 ideas, ₹900 avg"),
    ([_bt("CE")], {"n": 412, "mean_net_rupees": -210.0, "mean_net_r": -0.21}, L.WATCH,
     "Watch: 412 paper ideas, -0.21 R, −₹210 avg, but the rupee average after costs is not positive and the R "
     "average after costs is not positive"),
    ([_bt("CE")], {"n": 30, "mean_net_rupees": 0.0, "mean_net_r": 0.0}, L.WATCH,
     "Watch: 30 paper ideas, +0.00 R, ₹0 avg, but the rupee average after costs is not positive and the R average "
     "after costs is not positive"),
    # T-2878 (owner 5 Nov): rupees positive but R negative is not proven (live INTRADAY_BREAKOUT: +₹147, -0.06 R)
    ([_bt("CE")], {"n": 100, "mean_net_rupees": 147.0, "mean_net_r": -0.0625}, L.WATCH,
     "Watch: 100 paper ideas, -0.06 R, +₹147 avg, but the R average after costs is not positive"),
    # T-2878: a backtest that loses money after costs does not support the type
    ([_bt("CE", expectancy_rs=-186.7)], {"n": 48, "mean_net_rupees": 351.0, "mean_net_r": 0.2033}, L.WATCH,
     "Watch: 48 paper ideas, +0.20 R, +₹351 avg, but the backtest does not support it yet (120 modelled trades, "
     "−₹187 per trade after costs)"),
    ([_bt("CE")], {"n": 30, "mean_net_rupees": 45.0, "mean_net_r": 0.05}, L.PROVEN,
     "Proven: 30 paper ideas, +0.05 R, +₹45 avg (backtest not certified yet)"),
    ([_bt("CE", cert="CERTIFIED")], {"n": 41, "mean_net_rupees": 120.0, "mean_net_r": 0.12}, L.READY,
     "Ready for your review: 41 paper ideas, +0.12 R, +₹120 avg, backtest certified, awaiting the owner's approval"),
    ([_bt("PE", cert="CERTIFIED", approval="APPROVED")], {"n": 41, "mean_net_rupees": 120.0, "mean_net_r": 0.12}, L.READY,
     "Ready for your review: 41 paper ideas, +0.12 R, +₹120 avg, backtest certified, owner approved"),
])
def test_the_stage_from_fixed_facts(families, record, state, text):
    records = {STAGED: with_days(record)} if record else {}
    out = L.stage(STAGED, families, records, CFG)
    assert (out["state"], out["text"]) == (state, text)
    assert out["label"] == "Staged breakout (option buy)"


def test_an_untested_type_never_jumps_to_proven():
    proven_paper = {STAGED: {"n": 500, "mean_net_rupees": 999.0}}
    assert L.stage(STAGED, [], proven_paper, CFG)["state"] == L.RESEARCH
    # an equity backtest row is not evidence for an option type, nor an option row for an option sell
    assert L.stage(STAGED, [_bt("BUY")], proven_paper, CFG)["state"] == L.RESEARCH
    sell = ("STAGED_BREAKOUT", "SELL", "OPTION")
    assert L.stage(sell, [_bt("CE")], {sell: {"n": 500, "mean_net_rupees": 999.0}}, CFG)["state"] == L.RESEARCH
    assert L.stage(("STAGED_BREAKOUT", "SELL", "EQUITY"), [_bt("SELL")], {}, CFG)["state"] == L.BACKTESTED


def test_an_unreadable_input_gives_no_stage():
    assert L.stage(STAGED, None, {}, CFG) == {**L.stage(STAGED, None, {}, CFG), "state": None,
                                              "text": "Stage unknown: the backtest evidence could not be read"}
    assert L.stage(STAGED, [_bt("CE")], None, CFG)["text"] == "Stage unknown: the paper record could not be read"
    assert L.stage(STAGED, [_bt("CE")], {}, None)["text"] == "Stage unknown: the proof rule could not be read"


def test_stages_list_every_type_with_evidence_or_a_record():
    rows = L.stages([_bt("CE"), _bt("PE"), _bt("BUY", family="SWING")], {("X", "BUY", "OPTION"): {"n": 3, "mean_net_rupees": 1.0}},
                    CFG)
    assert [(tuple(r["type"]), r["state"]) for r in rows] == [
        (STAGED, L.BACKTESTED), (("SWING", "BUY", "EQUITY"), L.BACKTESTED), (("X", "BUY", "OPTION"), L.RESEARCH)]


def test_the_route_and_the_desk_read(tmp_path, monkeypatch):
    body = L.view(tmp_path / "none.sqlite3", backtest_source=lambda: {"state": "OK", "families": [_bt("CE")]})
    assert body["label"] == "LIVE-DATA PAPER OUTCOME" and body["ladder"][-1] == L.READY
    # no paper ledger built: the paper record is unreadable, said so (never "Backtested, no paper idea")
    assert body["types"][0]["text"] == "Stage unknown: the paper record could not be read"
    failed = L.view(tmp_path / "none.sqlite3", backtest_source=lambda: {"state": "UNAVAILABLE", "families": []})
    assert failed["types"] == []
    # the Desk never builds a backtest answer: none kept yet = stated as unreadable
    monkeypatch.setitem(L._KEPT, "families", None)
    desk = L.desk_stages({STAGED: {"n": 23, "mean_net_rupees": -180.0}}, CFG)
    assert desk["STAGED_BREAKOUT|BUY|OPTION"]["text"] == "Stage unknown: the backtest evidence could not be read"


def test_the_desk_reads_the_backtest_answer_the_page_kept(tmp_path, monkeypatch):
    from ideas import backtest_summary
    monkeypatch.setitem(L._KEPT, "families", None)
    monkeypatch.setattr(backtest_summary, "_page_build", lambda: {"state": "OK", "families": [_bt("CE")]})
    f = tmp_path / "gate.sqlite3"
    f.write_text("x")
    backtest_summary._kept_page(f, "t2642-v1", [f])   # the page route's kept read hands its rows to the lifecycle
    desk = L.desk_stages({STAGED: {"n": 23, "mean_net_rupees": -180.0}}, CFG)
    assert desk["STAGED_BREAKOUT|BUY|OPTION"]["text"] == "Paper testing: 23 of 30 ideas, −₹180 avg"

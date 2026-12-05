"""The edge record on the Ideas card and in the alert (owner 19 Nov 2026: "model them and refine so it can provide details of the edge %").
A stand-in table under a temp data root, SIMULATED cards, no network, no clock. Fails on the old code: neither the card's Past results nor the
alert facts carried the setup's edge, and there was no cached read of the table outside the route."""
from __future__ import annotations

import json
import os

import pytest

from ideas import edge_record, idea_detail
from ideas.alerts import notice
from shared.contracts import edge_table as et


def _row(level, family, side, grade, **kw):
    return {"id": f"{level}|{family}|{side}", "level": level, "family": family, "layer": "MODELLED", "side": side, "regime_key": None,
            "unit_short": "of the risk", "decimals": 1, "n": 466, "win_pct": 52.4, "edge_pct": 16.8, "edge_pct_low": 7.8, "edge_pct_high": 26.6,
            "grade": grade, **kw}


TABLE = {"schema": et.SCHEMA, "generated_at": "2026-11-19T20:00:00+00:00", "label": et.LABEL,
         "rows": [_row("family", "ORB60", "CE", et.SMALL_EDGE),
                  _row("family", "ORB60", "PE", et.NO_EDGE, n=138, edge_pct=-3.0, edge_pct_low=-9.0, edge_pct_high=3.0),
                  _row("family", "TINY", "CE", et.NOT_TESTED, n=12, edge_pct=None),
                  _row("paper_family", "STAGED_BREAKOUT", "BUY", et.NO_EDGE, n=563, edge_pct=-2.9)]}


def _item(family="ORB60", option_type="CE", **pay):
    return {"event_id": "e1", "category": "OPTION_IDEA", "symbol": "NIFTY",
            "payload": {"idea_id": "I-1", "symbol": "NIFTY", "family": family, "side": "BUY", "price": 120.0,
                        "contract": {"tradingsymbol": "NIFTY26NOV25300CE", "option_type": option_type}, "detail": {}, **pay}}


@pytest.fixture()
def root(tmp_path, monkeypatch):
    edge_record._kept.clear()
    monkeypatch.delenv("MIA_BACKTEST_DATA_DIR", raising=False)
    monkeypatch.setenv("MM_BACKTEST_DATA_DIR", str(tmp_path))
    return tmp_path


def test_legacy_backtest_data_root_is_used_when_the_current_name_is_unset(monkeypatch, tmp_path):
    monkeypatch.delenv("MM_BACKTEST_DATA_DIR", raising=False)
    monkeypatch.setenv("MIA_BACKTEST_DATA_DIR", str(tmp_path))
    assert edge_record.data_root() == tmp_path


def _write(root, table):
    p = et.path(root)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(table), encoding="utf-8")


def test_the_card_says_the_tables_own_sentence_for_its_family_and_option_side(root):
    _write(root, TABLE)
    ce, pe = edge_record.for_card(_item(option_type="CE")), edge_record.for_card(_item(option_type="PE"))
    assert ce["state"] == "OK" and ce["grade"] == "small edge" and ce["n"] == 466
    assert ce["text"].startswith("Our record for this setup: 466 trades, win 52 %, edge +16.8 % of the risk per trade (95 % range +7.8 to +26.6). Grade: small edge")
    assert ce["text"].endswith("Measured on past data, not a promise.") and ce["label"] == et.LABEL
    assert pe["grade"] == "no edge" and pe["n"] == 138   # the other side has its own record


def test_a_family_only_in_the_paper_ledger_reads_its_buy_row(root):
    _write(root, TABLE)
    got = edge_record.for_card(_item("STAGED_BREAKOUT", "CE"))
    assert got["grade"] == "no edge" and got["n"] == 563


def test_no_table_a_half_written_table_or_an_unknown_setup_read_no_record_never_a_grade(root):
    none = edge_record.for_card(_item())
    assert none == {"state": "NO_RECORD", "text": et.NO_RECORD, "grade": None, "n": 0, "label": et.LABEL}
    et.path(root).parent.mkdir(parents=True, exist_ok=True)
    et.path(root).write_text("{half", encoding="utf-8")
    assert edge_record.for_card(_item())["grade"] is None and edge_record.for_alert(_item()) is None
    _write(root, TABLE)
    assert edge_record.for_card(_item("NO_SUCH_FAMILY"))["state"] == "NO_RECORD"
    assert edge_record.for_card({"payload": {}})["state"] == "NO_RECORD"   # no family, no guess
    assert edge_record.for_card(None)["state"] == "NO_RECORD"


def test_a_setup_with_too_few_trades_reads_not_tested(root):
    _write(root, TABLE)
    got = edge_record.for_card(_item("TINY"))
    assert got["grade"] == "not tested" and "Not tested" in got["text"]
    assert edge_record.for_alert(_item("TINY")) == {"grade": "not tested", "n": 12}


def test_the_table_is_read_once_until_the_file_moves(root, monkeypatch):
    _write(root, TABLE)
    reads = []
    real = et.read
    monkeypatch.setattr(et, "read", lambda r: (reads.append(1), real(r))[1])
    for _ in range(25):   # twenty-five cards in one list: one file read
        edge_record.for_card(_item())
    assert len(reads) == 1
    _write(root, {**TABLE, "generated_at": "2026-11-20T20:00:00+00:00", "rows": TABLE["rows"][:1]})
    os.utime(et.path(root), None)
    assert edge_record.for_card(_item("ORB60", "PE"))["state"] == "NO_RECORD" and len(reads) == 2


def test_the_idea_case_past_results_card_carries_the_edge_record(root):
    _write(root, TABLE)
    card = idea_detail.past_card(_item())
    assert card["edge"]["grade"] == "small edge" and card["edge"]["text"].startswith("Our record for this setup: 466 trades")
    edge_record._kept.clear()
    et.path(root).unlink()
    assert idea_detail.past_card(_item())["edge"]["state"] == "NO_RECORD"


def test_the_alert_facts_carry_grade_and_trades_only_and_leave_it_out_without_a_record(root):
    _write(root, TABLE)
    row = _item("ORB60", "PE")
    got = notice.facts_of(row, in_session=lambda _n: True, lookup=lambda k: None)
    assert got["edge"] == {"grade": "no edge", "n": 138}
    edge_record._kept.clear()
    et.path(root).unlink()
    assert "edge" not in notice.facts_of(row, in_session=lambda _n: True, lookup=lambda k: None)

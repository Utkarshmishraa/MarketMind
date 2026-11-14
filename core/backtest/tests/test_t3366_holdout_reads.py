"""T-3366 (review 12 Nov, F7): a holdout is spent once any analysis reads it, even when a pre-registration is edited later; every spend
is an append-only ledger event with its date, reader and approval reference, and every holdout printout says "holdout spent on <date>
by <what>". Fails on the old code: there was no READ event, no approval field and no spent words (only pre-registration digests).

Ledger copies in tmp_path (conftest); no market data, no Kite, no orders.
"""
from __future__ import annotations

import json

import pytest

from backtest import trial_ledger as tl
from backtest.core import holdout_once as ho


def test_an_analysis_read_spends_the_window_even_after_its_preregistration_is_edited(tmp_path):
    ledger, prereg = tmp_path / "spent.jsonl", tmp_path / "t9999_prereg.json"
    prereg.write_text(json.dumps({"id": "T-9999 variants"}), encoding="utf-8")
    window = (ho.BACKTEST_HOLDOUT, "2024-08-27")
    assert not ho.marker(prereg, tmp_path / "out", ledger, window).exists()
    ho.record_read(*window, "T-9998 (family loss breakdown)", "2026-11-14", None, "stats.json HOLDOUT rows", ledger)
    prereg.write_text(json.dumps({"id": "T-9999 variants, edited after the read"}), encoding="utf-8")
    renamed = tmp_path / "t9999_prereg_v2.json"
    prereg.rename(renamed)
    assert ho.window_spent(*window, ledger=ledger) and ho.marker(renamed, tmp_path / "out", ledger, window).exists()
    assert not ho.window_spent(ho.BACKTEST_HOLDOUT, "2026-01-01", ledger)   # another window's first session: unspent


def test_spend_events_are_appended_never_rewritten_and_carry_date_reader_and_approval(tmp_path):
    ledger = tmp_path / "spent.jsonl"
    ho.record_read(ho.BACKTEST_HOLDOUT, "2024-08-27", "T-1 (a)", "2026-11-14", "owner 14 Nov", "x", ledger)
    before = ledger.read_text(encoding="utf-8")
    ho.record_read(ho.BACKTEST_HOLDOUT, "2024-08-27", "T-2 (b)", "2026-11-15", None, "y", ledger)
    assert ledger.read_text(encoding="utf-8").startswith(before)
    rows = ho.window_reads(ho.BACKTEST_HOLDOUT, ledger=ledger)
    assert [(r["reader"], r["read_on"], r["approval_ref"]) for r in rows] == [("T-1 (a)", "2026-11-14", "owner 14 Nov"),
                                                                              ("T-2 (b)", "2026-11-15", None)]
    with pytest.raises(ValueError):
        ho.record_read(ho.BACKTEST_HOLDOUT, "2024-08-27", "", "2026-11-15", None, "y", ledger)   # a read names its reader
    prereg = tmp_path / "p.json"
    prereg.write_text("{}", encoding="utf-8")
    ho.marker(prereg, tmp_path / "out", ledger).write_text(json.dumps({"ticket": "T-3", "owner": "approved one read"}))
    assert ho.ledger_rows(ledger)[-1]["approval_ref"] == "approved one read"


def test_the_words_name_date_reader_and_a_missing_approval_and_the_backtest_page_carries_them(tmp_path):
    ledger = tmp_path / "spent.jsonl"
    ho.record_read(ho.BACKTEST_HOLDOUT, "2024-08-27", "T-3569 (44 EMA)", "2026-11-14", None, "x", ledger)
    ho.record_read(ho.BACKTEST_HOLDOUT, "2024-08-27", "T-3587 (families)", "2026-11-14", "owner", "y", ledger)
    words = ho.spent_words(ho.window_reads(ho.BACKTEST_HOLDOUT, ledger=ledger))
    assert words == ("holdout spent on 2026-11-14 by T-3569 (44 EMA) (no recorded approval); 2026-11-14 by T-3587 (families) (2 reads)")
    got = tl.study_evidence([], ho.ledger_rows(ledger), None)
    assert got["holdout_windows"] == [{"window": ho.BACKTEST_HOLDOUT, "holdout_from": "2024-08-27", "reads": 2, "words": words}]
    assert got["holdouts"][0]["words"].startswith("holdout spent on 2026-11-14 by T-3569")


def test_the_committed_ledger_records_the_t3569_and_t3587_family_holdout_reads():
    real = ho.Path(ho.__file__).resolve().parents[1] / "holdout_spent.jsonl"
    readers = [r["reader"] for r in ho.window_reads(ho.BACKTEST_HOLDOUT, "2024-08-27", real)]
    assert any(r.startswith("T-3569") for r in readers) and any(r.startswith("T-3587") for r in readers)

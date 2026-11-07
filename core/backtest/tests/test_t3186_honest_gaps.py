"""T-3186: run_day called any gap a DATA_GAP, so every replay of 2-6 Nov said so although capture was complete, and a snapshot with no
data folder claimed "OPTION_BARS_MISSING, 93 of 93". Each gap now says why; only a real loss is a DATA_GAP. Simulated names."""
from __future__ import annotations

import json

import pytest

from backtest.sandbox import report as rp
from backtest.sandbox import run_day

FACTS = {"stored": {"SBIN", "NIFTY_50", "SBIN26NOV900CE"}, "fno": {"SBIN", "TCS"}, "tape": {"SBIN26NOV900CE"}}


@pytest.mark.parametrize("key,cause", [
    ("bars:1m:THINCO", rp.NEVER_STREAMED),                 # audit A3
    ("quotes:NSE:THINCO", rp.NEVER_STREAMED),              # audit B2
    ("quotes:NSE:SBIN", rp.ASKED_TOO_EARLY),               # audit B1: the 09:15 screen, bars held
    ("quotes:SBIN26NOV900CE", rp.ASKED_TOO_EARLY),         # audit C2: on the tape, asked before its first quote
    ("quotes:WIPRO26NOV200CE", rp.NEVER_LEASED),           # audit C1
    ("bars:1m:WIPRO26NOV200CE", rp.NEVER_LEASED),          # audit A1
    ("catalogue:NFO:tick_size", rp.TICK_SIZE_MISSING),     # audit D
    ("bars:1m:TCS", rp.REAL_LOSS),                         # an F&O stock with no bars at all
    ("bars:1m:NIFTY_BANK", rp.REAL_LOSS),
    ("quotes:tape", rp.REAL_LOSS),
    ("catalogue:NFO", rp.REAL_LOSS),
])
def test_each_gap_says_why(key, cause):
    assert rp.gap_cause(key, **FACTS) == cause


def test_an_unknown_f_and_o_list_never_hides_a_stock():
    assert rp.gap_cause("bars:1m:THINCO", stored=set(), fno=set(), tape=set()) == rp.REAL_LOSS


def test_only_a_real_loss_is_a_data_gap_and_the_page_gets_plain_words():
    items = rp.classified([("bars:1m:THINCO", "x"), ("quotes:NSE:SBIN", "y")], **FACTS)
    summary = rp.gap_summary(items)
    assert summary["state"] == "CLEAR" and summary["total"] == 2
    assert summary["plain"].startswith("no data lost; ") and "1 stocks never on the stream" in summary["plain"]
    worse = rp.gap_summary(rp.classified([("bars:1m:TCS", "x"), ("bars:1m:THINCO", "y")], **FACTS))
    assert worse["state"] == "DATA_GAP" and worse["plain"].startswith("1 real data lost")


def test_an_older_run_with_no_cause_counts_as_real():
    summary = rp.gap_summary([{"key": "bars:X", "detail": "d", "state": "DATA_GAP"}])
    assert summary["state"] == "DATA_GAP" and summary["split"] == {rp.REAL_LOSS: 1}
    assert rp.gap_summary([])["state"] == "CLEAR" and rp.gap_summary([])["plain"] == ""


def test_the_tape_names_lose_their_exchange(tmp_path):
    tape = tmp_path / "option_quotes.ndjson"
    tape.write_text(json.dumps({"symbol": "NFO:SBIN26NOV900CE"}) + "\nnot json\n", encoding="utf-8")
    assert run_day.tape_names([tape]) == {"SBIN26NOV900CE"}

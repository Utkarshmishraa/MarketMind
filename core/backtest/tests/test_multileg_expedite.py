"""Owner 16 Nov 2026 night: expedite the multi-leg certification honestly. A credit structure's stop is a multiple of the
credit received (capped by its max loss); the set "replayed from recorded quotes" is kept apart and counts at most half
of the required sessions and trades; the earliest certifiable date follows the trading calendar (holidays); the window
is registered once and refused once read; a stream line's touch with its quantity is a book. Fixed clock, fixture tapes,
SIMULATED.

Old behaviour: every stop was a share of the max loss, a replayed row could not exist or was read as live evidence,
there was no status read or earliest date, the window was 4 - 29 Jan 2027, and a taped stream line (no depth) was no
book, so the 4 NIFTY Strategy ideas of 16 Nov did not form."""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta

import pytest

from backtest import multileg_certify as mc
from backtest import multileg_quotes as mq
from backtest.tests.test_multileg_certification_path import (BUY, DAY, ENTRY, SELL, at, days, line, paper, tape)
from shared.contracts import multileg_exits as mx
from shared.session import IST

CREDIT_EXITS = {"target_pct": 50.0, "target_of": "MAX_PROFIT", "stop_pct": 50.0, "time_stop_sessions": 5}


# ── the credit stop ───────────────────────────────────────────────────────────────────────────────────────────────
def test_the_credit_stop_is_a_multiple_of_the_credit_capped_by_the_max_loss():
    exits = mx.paper_exits(CREDIT_EXITS, "CREDIT", {"credit_stop_multiple": 2.0})
    assert exits["stop_credit_multiple"] == 2.0
    # received 3,000: exit when closing costs 6,000, a loss of 3,000 (one credit), under the max loss 10,000
    assert mx.stop_loss(exits, -3000.0, 10000.0) == 3000.0
    # the max loss caps it: received 6,000 on a 9,000 max loss -> at most 9,000, not 6,000 x (2 - 1) ... = 6,000
    assert mx.stop_loss({**exits, "stop_credit_multiple": 3.0}, -6000.0, 9000.0) == 9000.0
    terms = mx.stop_terms(exits, "CREDIT", 3000.0, 10000.0)
    assert terms == {"basis": mx.CREDIT_MULTIPLE, "multiple": 2.0, "received": 3000.0, "exit_at": 6000.0,
                     "loss": 3000.0, "capped": False}
    # a debit structure keeps the share of the debit paid (old rule): 50 % of a 3,900 debit
    debit = mx.paper_exits(CREDIT_EXITS, "DEBIT", {"credit_stop_multiple": 2.0})
    assert "stop_credit_multiple" not in debit and mx.stop_loss(debit, 3900.0, 3900.0) == 1950.0
    assert mx.stop_terms(debit, "DEBIT", 3900.0, 3900.0)["exit_at"] == 1950.0
    assert mx.load()["credit_stop_multiple"] == 2.0          # the configured start value


def credit_alert():
    """A bear call credit spread: sell 25000 CE at 100, buy 25200 CE at 40 -> credit 60 x 65 = 3,900."""
    idea = {"template": "BEAR_CALL_CREDIT", "underlying": "NIFTY", "expiry": "2026-11-24", "net": "CREDIT",
            "priced_at": at(10, 0).isoformat(), "margin": {"state": "ok", "final": 40000.0},
            "legs": [{"side": "SELL", "type": "CE", "strike": 25000.0, "lots": 1.0, "lot_size": 65,
                      "tradingsymbol": BUY, "exchange": "NFO", "price": 99.0},
                     {"side": "BUY", "type": "CE", "strike": 25200.0, "lots": 1.0, "lot_size": 65,
                      "tradingsymbol": SELL, "exchange": "NFO", "price": 41.0}]}
    return {"alert_id": "c1", "session": DAY.isoformat(), "first_fired_at": at(10, 0, 5).isoformat(),
            "detail": {"idea": idea}}


def test_the_paper_record_stops_a_credit_structure_when_closing_costs_twice_the_credit(tmp_path):
    from option_charges import load_costs
    # entry: sell at the bid 99, buy at the ask 41 -> credit 58 x 65 = 3,770. At the close the spread costs
    # 162 - 39 = 123 x 65 = 7,995 to close (above 2 x 3,770 = 7,540): a loss of 4,225 >= one credit -> STOP.
    # The old stop (50 % of the max loss (200 - 58) x 65 = 9,230 -> 4,615) would have held it.
    rows = ENTRY + [line(BUY, at(15, 29, 40), 161.0, 162.0), line(SELL, at(15, 29, 45), 39.0, 40.0)]
    books = mq.TapeBooks([tape(tmp_path, rows)])
    templates = {"BEAR_CALL_CREDIT": {"exits": CREDIT_EXITS}}
    cfg = mq.load_config()
    pkg = mq.package_of(credit_alert(), templates, cfg["exits"])
    assert pkg["exits"]["stop_credit_multiple"] == 2.0
    row = mq.run_package(pkg, books_at=books.books_at, closes=[(DAY, at(15, 30))], settle=lambda d: None,
                         costs=load_costs(), cfg=cfg)
    assert row["outcome"] == "STOP" and row["gross"] == pytest.approx(-4225.0)
    old = mq.package_of(credit_alert(), templates, {})          # no multiple configured: the share of the max loss
    held = mq.run_package(old, books_at=books.books_at, closes=[(DAY, at(15, 30))], settle=lambda d: None,
                          costs=load_costs(), cfg=cfg)
    assert held["outcome"] == "OPEN"


# ── a stream line's touch is a book ───────────────────────────────────────────────────────────────────────────────
def test_a_taped_stream_line_with_touch_and_quantity_is_a_one_level_book_without_quantity_none():
    when = at(9, 22, 5).isoformat()
    ws = {"tradingsymbol": BUY, "source": "KITE_WS_LIVE", "leg": {"bidprice": 233.8, "askPrice": 234.65,
                                                               "bidQty": 195.0, "askQty": 520.0},
          "replay": {"recorded_at": when}}
    q = mq.tape_quote(ws)
    assert q is not None and q.bids == ((233.8, 195),) and q.asks == ((234.65, 520),)
    assert mq.tape_quote({**ws, "leg": {"bidprice": 233.8, "askPrice": 234.65}}) is None   # no quantity: no book
    assert mq.ENGINE == "quotes-2"


# ── the replayed set: apart and capped ────────────────────────────────────────────────────────────────────────────
def replayed(day, net=900.0):
    return {**paper(day, net), "provenance": "REPLAYED"}


def test_the_replayed_set_counts_at_most_half_of_the_sessions_and_trades_newest_first():
    cfg = mc.load_config()
    assert mc.caps(cfg) == (10, 15)
    old = [replayed(d) for d in days(date(2026, 10, 1), 18)]
    forward = [paper(d, 900.0 + (i % 5) * 40) for i, d in enumerate(days(date(2026, 11, 16), 12))]
    got = mc.evaluate(old + forward, cfg, today=date(2026, 12, 2), variants=18)
    src = got["sources"]
    assert src["replayed"]["sessions"] == 18 and src["replayed"]["counted_sessions"] == 10
    assert src["forward"]["sessions"] == 12 and got["dev"]["sessions"] == 22 and got["dev"]["trades"] == 22
    counted = mc.counted_replayed([r for r in old], cfg)
    assert sorted({r["decided_at"][:10] for r in counted}) == [d.isoformat() for d in days(date(2026, 10, 1), 18)[-10:]]
    assert not got["development_passes"]                     # 22 of 30 trades: replayed rows never fill the gap
    assert "(12 forward, 10 replayed from recorded quotes)" in got["checks"][0]["words"]
    only_replayed = mc.evaluate([replayed(d) for d in days(date(2026, 9, 1), 40)], cfg, today=date(2026, 12, 2),
                                variants=18)
    assert only_replayed["dev"]["sessions"] == 10 and not only_replayed["development_passes"]
    assert "(10 replayed from recorded quotes)" in mc.words(only_replayed, cfg)


def test_the_window_reads_forward_rows_only_and_waits_for_its_trades_to_close():
    cfg = mc.load_config()
    inside = [replayed(d) for d in days(date(2026, 12, 15), 12)]
    assert mc.holdout_reading(inside, cfg)["trades"] == 0
    open_row = {"template": "BULL_CALL_DEBIT", "underlying": "NIFTY", "state": mq.FORMED, "outcome": "OPEN",
                "decided_at": at(10, 0, day=date(2026, 12, 30)).isoformat()}
    dev = [paper(d, 900.0 + (i % 5) * 40) for i, d in enumerate(days(date(2026, 10, 1), 40))]
    due = mc.evaluate(dev, cfg, today=date(2027, 1, 4), variants=18)
    waits = mc.evaluate(dev + [open_row], cfg, today=date(2027, 1, 4), variants=18)
    assert due["holdout_due"] and not waits["holdout_due"] and waits["window_open_trades"] == 1


def test_the_paper_ledger_keeps_the_replayed_set_in_its_own_table(tmp_path):
    from ideas import paper_multileg
    from ideas.paper_ledger import PaperLedger
    ledger = PaperLedger(tmp_path / "paper-ledger.sqlite3")
    row = {"id": "r1", "template": "IRON_CONDOR", "underlying": "NIFTY", "state": mq.FORMED, "outcome": "TIME",
           "decided_at": at(10, 0, day=date(2026, 11, 12)).isoformat(), "net": 500.0, "net_stress": 400.0}
    assert paper_multileg.store_replayed(ledger, [row], {"r1": "2026-11-12"}, "2026-11-17T00:00:00+00:00") == 1
    with ledger.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM paper_multileg").fetchone()[0] == 0
        assert conn.execute("SELECT provenance FROM paper_multileg_replayed").fetchone()[0] == "REPLAYED"
        rows = paper_multileg.stored(conn)
    assert [r["provenance"] for r in rows] == ["REPLAYED"] and mc.provenance(rows[0]) == mc.REPLAYED


# ── the status read and its earliest date ─────────────────────────────────────────────────────────────────────────
def test_the_earliest_date_counts_trading_sessions_over_the_holidays():
    import shared.session
    sched = shared.session.load()
    assert sched.is_trading_day(date(2026, 11, 24)) is False and sched.is_trading_day(date(2026, 12, 25)) is False
    cfg = mc.load_config()
    old = [replayed(d) for d in days(date(2026, 10, 1), 10)]
    # the evening of 16 Nov: forward 1 trade; 30 - 10 replayed - 1 = 19 more forward sessions; 17 Nov .. 14 Dec holds 19
    # (24 Nov is a holiday), so it is just possible: development complete on 14 Dec, the window 15 - 31 Dec holds 12
    # sessions (25 Dec a holiday); 1 Jan 2027 is not in the verified calendar -> "after 31 Dec" once it is loaded
    reading = mc.evaluate(old + [paper(date(2026, 11, 16), 900.0)], cfg, today=date(2026, 11, 16), variants=18)
    st = mc.status(reading, cfg, today=date(2026, 11, 16), schedule=sched)
    assert st["more_forward_sessions"] == 19 and st["sessions_left_before_window"] == 19
    assert st["dev_complete_by"] == "2026-12-14" and st["window_sessions"] == 12
    assert "after 31 Dec 2026" in st["earliest_words"]
    late = mc.status(reading, cfg, today=date(2026, 11, 17), schedule=sched)   # one session lost: no longer possible
    assert late["earliest"] is None
    assert late["earliest_words"] == "not in this window: 19 more forward sessions needed, 18 left before 15 Dec 2026"
    assert any("of 30 trades" in m for m in st["missing"])


def test_with_a_verified_next_session_the_earliest_date_is_the_first_session_after_the_window():
    import shared.session
    sched = shared.session.load()
    cfg = mc.load_config()
    cfg = {**cfg, "certification": {**cfg["certification"], "holdout_from": "2026-11-30", "holdout_to": "2026-12-11"}}
    old = [replayed(d) for d in days(date(2026, 10, 1), 10)]
    fwd = [paper(d, 900.0) for d in days(date(2026, 10, 26), 25) if sched.is_trading_day(d) and d < date(2026, 11, 30)]
    reading = mc.evaluate(old + fwd, cfg, today=date(2026, 11, 27), variants=18)
    st = mc.status(reading, cfg, today=date(2026, 11, 27), schedule=sched)
    assert st["earliest"] == "2026-12-14"                     # Mon after Fri 11 Dec
    assert st["earliest_words"].startswith("certifiable 14 Dec 2026 at the earliest")


# ── the one-time window ───────────────────────────────────────────────────────────────────────────────────────────
def test_the_window_is_registered_once_per_family_and_refused_once_read(tmp_path):
    from backtest.core import holdout_once
    cfg = mc.load_config()
    ledger = tmp_path / "holdout_spent.jsonl"
    cells = [("IRON_CONDOR", "NIFTY"), ("BULL_CALL_DEBIT", "NIFTY")]
    assert [r["state"] for r in mc.register_windows(cells, cfg, "ml-x", ledger)] == ["REGISTERED", "REGISTERED"]
    assert [r["state"] for r in mc.register_windows(cells, cfg, "ml-x", ledger)] == ["ALREADY_REGISTERED"] * 2
    holdout_once.record_read(mc.window_of("IRON_CONDOR", "NIFTY", cfg), cfg["certification"]["holdout_from"], "x",
                             "2027-01-04", None, "y", ledger=ledger)
    assert mc.register_windows(cells, cfg, "ml-y", ledger)[0]["state"] == "REFUSED"
    rows = [json.loads(x) for x in ledger.read_text().splitlines()]
    assert {r["from"] for r in rows if r["event"] == "CANDIDATE"} == {"2026-12-15"}


def test_the_committed_ledger_holds_the_window_unread_for_every_proposed_family():
    from backtest.core import holdout_once
    cfg = mc.load_config()
    for template, underlying in mc.proposer_cells():
        window = mc.window_of(template, underlying, cfg)
        assert not holdout_once.window_spent(window, cfg["certification"]["holdout_from"])
        assert holdout_once.window_candidates(window), window


# ── the replay uses decision-time data only ───────────────────────────────────────────────────────────────────────
def test_the_replay_reads_the_option_master_from_before_the_open_and_refuses_later_quotes(tmp_path):
    import asyncio
    from collections import Counter
    from backtest import multileg_retro as mr
    snaps = tmp_path / "catalogue" / "snapshots"
    snaps.mkdir(parents=True)
    for stamp in ("20261112T103049.292853Z", "20261113T103023.583782Z"):   # 16:00 IST on 12 and 13 Nov
        (snaps / f"nfo_options_{stamp}.json").write_text("{}", encoding="utf-8")
    assert mr.snapshot_before(tmp_path, at(9, 15, day=date(2026, 11, 13))).name.startswith("nfo_options_20261112")

    class Tape:
        def quote_at(self, name, when, relabel=False):
            stamped = when + timedelta(seconds=5) if name == SELL else when - timedelta(seconds=5)
            return {"tradingsymbol": name, "timestamp": stamped.isoformat(), "expiry": "2026-11-24",
                    "leg": {"bidprice": 40.0, "askPrice": 41.0}}
    refused = Counter()
    got = asyncio.run(mr.quote_reader(Tape(), at(10, 0), refused)([{"tradingsymbol": BUY}, {"tradingsymbol": SELL}]))
    assert got[BUY][0] is not None and got[SELL][0] is None and refused[SELL] == 1   # dated after the decision

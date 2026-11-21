"""T-4333 (owner 21 Nov 2026): how the studied channel trades and what its option ideas did on OUR recorded option prices.

Pins: the stored published table adds up to its own daily summaries once the VBL row sits on 19 Nov (and the one cut-off row of 16 Nov is
said, not invented); the parse check agrees, disagrees, says "not covered" and "no price" apart, never counting a gap as a miss; the
published payoff keeps the open row outside the closed rows; the replay reads recorded bars only (a missing contract is skipped, never
modelled), starts at the first bar at or after the idea minute and never later than five minutes; the measured half-spread is the median of
the two-sided quotes; the pre-registration names exactly the variants the tool runs.
"""
from __future__ import annotations

import gzip
import json
from datetime import date

from backtest.research import channel_style as cs
from backtest.research import real_chain as rc
from backtest.tools import channel_style_study as study

TABLE = json.loads(study.TABLE.read_text(encoding="utf-8"))


def _row(day, symbol, status, pnl, pct, side="CE", strike=100):
    return {"date": day, "kind": "Stock", "symbol": symbol, "strike": strike, "side": side, "status": status, "capital_ideal": 1000,
            "pnl_ideal": pnl, "pct_ideal": pct, "capital_1lot": 500, "pnl_1lot": pnl / 2, "pct_1lot": pct}


def test_the_stored_table_adds_up_to_its_own_summaries_with_the_vbl_row_on_19_nov():
    days = {d["day"]: d for d in cs.reconcile_days(TABLE)}
    assert [d for d, v in days.items() if not v["complete"]] == ["2026-11-16"], "only the day with a cut-off row does not add up"
    assert days["2026-11-16"]["rows_missing"] == 1 and days["2026-11-16"]["rupees_gap"] == -2750
    vbl = [r for r in TABLE["rows"] if r["symbol"] == "VBL"]
    assert len(vbl) == 1 and vbl[0]["date"] == "2026-11-19"
    assert days["2026-11-19"]["rupees_in_rows"] == 32198 and days["2026-11-18"]["rupees_in_rows"] == -6110


def test_an_ongoing_row_is_outside_the_daily_totals_and_outside_the_closed_payoff():
    table = {"rows": [_row("2026-11-20", "A", "SL", -100, -20), _row("2026-11-20", "B", "T1 & EXIT", 300, 30),
                      _row("2026-11-20", "C", "Ongoing", -500, -100)],
             "daily_summary": [["2026-11-20", "Fri", 2, 1, 1, 50.0, 200, 100]]}
    day = cs.reconcile_days(table)[0]
    assert day["complete"] and day["rows_shown"] == 3
    pay = cs.published_payoff(table)
    assert pay["closed_rows"] == 2 and pay["open_rows"] == 1 and pay["open_loss_rupees"] == -500
    assert pay["pct_ideal"]["win"]["k"] == 1 and pay["pct_ideal"]["payoff_ratio"] == 1.5


def _idea(day, name, strike, side, entry, stop, targets, outcome, close=None, partials=(), close_time=None):
    return {"id": f"{name}{day}", "idea_time": f"{day}T10:00+05:30", "underlying": name, "strike": float(strike), "side": side, "action": "BUY",
            "entry": entry, "stop": stop, "targets": targets, "outcome": outcome, "close_price": close, "close_time": close_time,
            "partials": [{"price": p} for p in partials], "stop_updates": [], "target_hits": []}


def test_the_parse_check_tells_agree_disagree_gap_and_not_covered_apart():
    table = {"rows": [_row("2026-11-17", "AAA", "T1 & TSL", 10, 30.0, strike=100), _row("2026-11-17", "BBB", "T1 & TSL", 10, 80.0, strike=200),
                      _row("2026-11-17", "CCC", "SL", -10, -30.0, strike=300), _row("2026-11-17", "DDD", "SL", -10, -30.0, strike=400),
                      _row("2026-11-20", "EEE", "SL", -10, -30.0, strike=500)], "daily_summary": []}
    trades = [_idea("2026-11-17", "AAA", 100, "CE", 10.0, 7.0, [13.0], "book profit", close=10.0, partials=[13.0], close_time="2026-11-17T12:00+05:30"),
              _idea("2026-11-17", "BBB", 200, "CE", 10.0, 7.0, [13.0], "book profit", close=10.0, partials=[13.0], close_time="2026-11-17T12:00+05:30"),
              _idea("2026-11-17", "CCC", 300, "CE", 10.0, 7.0, [13.0], "exit alert (no price)", close_time="2026-11-17T12:00+05:30")]
    got = {r["name"]: r["result"] for r in cs.parse_check(table, trades, audit_end="2026-11-17T12:01+05:30")["rows"]}
    assert got["AAA"] == "agrees" and got["BBB"] == "disagrees"
    assert got["CCC"] == "audit has the idea, the closing post carries no price"
    assert got["DDD"] == "idea not in the audit" and got["EEE"] == "not covered"
    counts = cs.parse_check(table, trades, audit_end="2026-11-17T12:01+05:30")
    assert counts["agree"] == 1 and counts["disagree"] == 1 and counts["covered"] == 4


def _write_contract(root, name, candles, **meta):
    folder = rc.folder(root)
    folder.mkdir(parents=True, exist_ok=True)
    doc = {"symbol": name, "underlying": "NIFTY", "expiry": "2026-11-26", "strike": 25300.0, "option_type": "CE", "lot_size": 65, "candles": candles, **meta}
    with gzip.open(folder / f"{name}.json.gz", "wt", encoding="utf-8") as fh:
        fh.write(json.dumps(doc))


def test_a_recorded_contract_is_read_with_its_lot_and_a_missing_one_is_none_never_a_model(tmp_path):
    rows = [[f"2026-11-18T10:{m:02d}:00+0530", 100 + m, 101 + m, 99 + m, 100.5 + m, 10, 5] for m in range(10)]
    _write_contract(tmp_path, "NIFTY26N2625300CE", rows)
    got = rc.find_contract(tmp_path, "NIFTY", date(2026, 11, 26), 25300.0, "CE")
    assert got and got["lot"] == 65 and len(got["t"]) == 10 and got["o"][0] == 100.0
    assert rc.find_contract(tmp_path, "NIFTY", date(2026, 11, 26), 25400.0, "CE") is None


def test_the_entry_bar_is_the_first_one_at_or_after_the_idea_minute_and_never_more_than_five_minutes_later(tmp_path):
    rows = [[f"2026-11-18T10:{m:02d}:00+0530", 100, 101, 99, 100, 10, 5] for m in (0, 1, 2, 20)]
    _write_contract(tmp_path, "X", rows)
    c = rc.read_contract(tmp_path, "X")
    from datetime import datetime
    from shared.session import IST
    at = lambda h, m: datetime(2026, 11, 18, h, m, tzinfo=IST).timestamp()
    assert rc.start_index(c, at(10, 1)) == 1
    assert rc.start_index(c, at(10, 3)) is None, "the next bar is 17 minutes away: no fill is invented"
    assert rc.start_index(c, at(10, 21)) is None


def test_the_measured_half_spread_is_the_median_of_the_two_sided_quotes(tmp_path):
    day = tmp_path / "live_sessions" / "2026-11-18"
    day.mkdir(parents=True)
    lines = []
    for bid, ask in [(99, 101), (98, 102), (99.5, 100.5), (99, 101), (0, 101), (99, 101)]:
        lines.append(json.dumps({"q": {"leg": {"tradingsymbol": "S1", "bidprice": bid, "askPrice": ask}}}))
    with gzip.open(day / "option_quotes.ndjson.gz", "wt", encoding="utf-8") as fh:
        fh.write("\n".join(lines))
    halves = rc.measured_halves(tmp_path, date(2026, 11, 18))
    assert round(halves["S1"], 4) == 0.01, "one-sided quotes are not counted; (ask - bid) / (ask + bid) is the half-spread"
    assert rc.measured_halves(tmp_path, date(2026, 11, 19)) == {}


def test_their_plan_takes_the_ideas_own_stop_and_targets_and_the_preregistration_names_exactly_the_variants_run():
    plans = study.their_plans(_idea("2026-11-17", "AAA", 100, "CE", 10.0, 7.5, [12.0, 15.0], "book profit"))
    assert set(plans) == set(study.THEIR)
    p = plans["THEIR_BOOK50_EOD"]
    assert abs(p.stop_pct - 0.25) < 1e-9 and p.targets == (0.2, 0.5) and p.book == (0.5, 0.25) and p.stop_after == ("cost", "prev")
    assert study.their_plans(_idea("2026-11-17", "AAA", 100, "CE", None, None, [], "x")) == {}
    pre = json.loads(study.PREREG.read_text(encoding="utf-8"))
    named = pre["variants"]["their_exit_styles"] + pre["variants"]["registered_alternatives"]
    assert named == study.variants() and pre["variants"]["count"] == len(named)


def test_the_bootstrap_is_seeded_and_brackets_the_mean():
    a = study.boot_mean([0.1, -0.2, 0.3, 0.0, 0.1])
    assert a == study.boot_mean([0.1, -0.2, 0.3, 0.0, 0.1]) and a["lo"] <= a["mean"] <= a["hi"]
    assert study.boot_mean([]) == {"n": 0}

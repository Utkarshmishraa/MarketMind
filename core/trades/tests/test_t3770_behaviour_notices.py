"""T-3770 slice: behaviour notices from your own record. One test per trigger on fixture trades (SIMULATED, no clock: the facts
come in), the thresholds read from config/behaviour_notices.yaml (UNCALIBRATED), at most one notice at a time, and the guard
that a notice can change no gate. Fails on the old code: there was no behaviour_notices module."""
from __future__ import annotations

import re
from pathlib import Path

from trades import behaviour_notices as bn

CFG = bn.load_config()


def trades(n, *, lots=1, net=-100.0, hold=60.0, session="2026-11-18"):
    return [{"session": session, "lots": lots, "net": net, "hold_minutes": hold, "contract": "X"} for _ in range(n)]


def test_the_committed_config_reads_and_a_missing_or_off_config_gives_no_notice(tmp_path):
    assert CFG and CFG["early_adverse_pct_index"] == 0.15 and CFG["early_adverse_pct_stock"] == 0.3
    assert bn.load_config(tmp_path / "missing.yaml") is None
    off = tmp_path / "off.yaml"
    off.write_text("behaviour_notices:\n  enabled: false\n", encoding="utf-8")
    assert bn.load_config(off) is None
    assert bn.while_open({"minutes_since_entry": 1}, {"pct": -5}, None) is None and bn.at_entry({}, [], {}, None) is None


def test_early_adverse_move_index_and_stock_thresholds_inside_the_window_only():
    index_call = {"gains_when": "rises", "underlying_kind": "index", "minutes_since_entry": 8}
    assert bn.while_open(index_call, {"pct": -0.14}, CFG) is None                       # under 0.15 %
    note = bn.while_open(index_call, {"pct": -0.16}, CFG)
    assert note["kind"] == "EARLY_ADVERSE" and "0.16% against you in the first 8 minutes" in note["text"]
    assert bn.while_open({**index_call, "minutes_since_entry": 11}, {"pct": -0.5}, CFG) is None   # after the window
    stock_put = {"gains_when": "falls", "underlying_kind": "stock", "minutes_since_entry": 5}
    assert bn.while_open(stock_put, {"pct": 0.25}, CFG) is None                         # stock needs 0.3 %
    assert bn.while_open(stock_put, {"pct": 0.31}, CFG)["kind"] == "EARLY_ADVERSE"      # a put loses when the stock rises
    assert bn.while_open(stock_put, {"pct": -1.0}, CFG) is None                         # moving your way: no notice


def test_oversize_against_the_median_of_the_last_30_trades_needs_a_record():
    history = trades(30, lots=2)
    assert bn.at_entry({"lots": 6, "session": "2026-11-18"}, history, {}, CFG) is None  # 3x exactly is not above
    note = bn.at_entry({"lots": 7, "session": "2026-11-18"}, history, {}, CFG)
    assert note["kind"] == "OVERSIZE" and note["n"] == 30 and "7 lots is more than 3 times your usual 2" in note["text"]
    assert bn.at_entry({"lots": 70, "session": "2026-11-18"}, trades(5, lots=2), {}, CFG) is None   # 5 trades: not a record


def test_a_stock_put_while_nifty_trends_up_and_unknown_trend_says_nothing():
    put = {"underlying_kind": "stock", "option_type": "PE", "session": "2026-11-18"}
    history = trades(1)
    assert bn.at_entry(put, history, {"nifty_day_up": True, "nifty_week_up": True}, CFG)["kind"] == "STOCK_PUT_IN_UPTREND"
    assert bn.at_entry(put, history, {"nifty_day_up": True, "nifty_week_up": None}, CFG) is None
    assert bn.at_entry(put, history, {"nifty_day_up": True, "nifty_week_up": False}, CFG) is None
    assert bn.at_entry({**put, "option_type": "CE"}, history, {"nifty_day_up": True, "nifty_week_up": True}, CFG) is None
    assert bn.at_entry({**put, "underlying_kind": "index"}, history, {"nifty_day_up": True, "nifty_week_up": True}, CFG) is None


def test_the_first_entry_of_the_session_and_at_most_one_notice_in_the_fixed_order():
    entry = {"lots": 1, "session": "2026-11-19", "underlying_kind": "stock", "option_type": "PE"}
    up = {"nifty_day_up": True, "nifty_week_up": True}
    assert bn.at_entry(entry, trades(3, session="2026-11-18"), {}, CFG)["kind"] == "FIRST_ENTRY"
    assert bn.at_entry(entry, [*trades(3, session="2026-11-18"), *trades(1, session="2026-11-19")], {}, CFG) is None
    both = bn.at_entry(entry, trades(3, session="2026-11-18"), up, CFG)
    assert both["kind"] == "STOCK_PUT_IN_UPTREND"                      # one notice: the put outranks the first entry
    big = bn.at_entry({**entry, "lots": 20}, trades(30, lots=1, session="2026-11-18"), up, CFG)
    assert big["kind"] == "OVERSIZE"                                    # and oversize outranks both


def test_a_short_hold_quotes_your_record_with_n_and_rupees_or_says_there_are_too_few():
    quick = trades(12, net=-690.0, hold=10.0)
    long_ones = trades(40, net=500.0, hold=90.0)
    note = bn.after_exit({"hold_minutes": 12.0}, [*quick, *long_ones], CFG)
    assert note["kind"] == "SHORT_HOLD" and (note["n"], note["avg_net"]) == (12, -690.0)
    assert note["text"] == "Held 12 minutes. Your trades closed inside 30 minutes lost ₹690 on average, 12 trades."
    few = bn.after_exit({"hold_minutes": 12.0}, [*trades(4, net=-690.0, hold=10.0), *long_ones], CFG)
    assert few["avg_net"] is None and "too few to say" in few["text"] and "₹" not in few["text"]
    assert bn.after_exit({"hold_minutes": 45.0}, quick, CFG) is None


def test_every_notice_is_labelled_advice_only_and_nothing_here_can_change_a_gate():
    note = bn.after_exit({"hold_minutes": 5.0}, trades(20, net=100.0, hold=5.0), CFG)
    assert note["advisory"] is True and "never an order" in note["label"]
    assert not {"block", "allow", "approve", "gate"} & set(note)
    source = Path(bn.__file__).read_text(encoding="utf-8")
    imports = " ".join(re.findall(r"^(?:from|import) (\S+)", source, re.M))
    assert not re.search(r"\b(ideas|broker|place_order|gate)\b", imports)     # no gate and no order path is imported
    assert "place_order" not in source and "modify_order" not in source

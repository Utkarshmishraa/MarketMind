"""T-4238: the numeric evidence of one channel idea: contract mapping, takeable now (stale is never takeable), our families near the
post, the after-day check on our recorded bars and the underlying's 15-minute trend. Synthetic data; fixed clock."""
from datetime import timedelta

from tests import channel_synth as s
from tests.channel_synth import clock  # noqa: F401 (fixture)

from aiad.channel_watch import evidence as ev
from aiad.channel_watch.contracts import Post
from aiad.channel_watch.parser import TradeBook


def trade(text, post_id="1", at=None):
    return TradeBook().apply(Post(post_id, at or s.at(9, 36), text)).trade


def quote(price, stamp, ask=None):
    return {"timestamp": stamp.isoformat(), "leg": {"lastPrice": price, "askPrice": ask, "timestamp": stamp.isoformat()}}


# ---- the contract ----

def test_the_contract_is_matched_on_name_strike_side_and_the_posted_expiry():
    got = ev.map_contract(trade(s.IDEA_INDEX), s.INSTRUMENTS)
    assert got["state"] == "OK" and got["tradingsymbol"] == "NIFTY26NOV23200CE" and got["token"] == 111 and got["lot_size"] == 75
    assert got["expiry"] == "2026-11-25" and got["is_index"] and got["basis"] == "the posted month and day"


def test_a_month_without_a_day_takes_the_first_expiry_of_the_month_and_says_so_and_no_month_takes_the_nearest():
    month = ev.map_contract(trade("BUY NIFTY 23200 CE NOV @ 184 target 205 sl 160"), s.INSTRUMENTS)
    assert month["expiry"] == "2026-11-25" and month["basis"] == "the posted month"
    none = ev.map_contract(trade("BUY NIFTY 23200 CE @ 184 target 205 sl 160"), s.INSTRUMENTS)
    assert none["expiry"] == "2026-11-25" and none["basis"].startswith("the nearest expiry")
    dec = ev.map_contract(trade("BUY NIFTY 23200 CE DEC @ 184 target 205 sl 160"), s.INSTRUMENTS)
    assert dec["tradingsymbol"] == "NIFTY26DEC23200CE"


def test_an_unlisted_strike_a_wrong_side_and_a_future_are_unmapped_never_nearest_strike():
    assert ev.map_contract(trade("BUY NIFTY 23250 CE 25 NOV @ 184 target 205 sl 160"), s.INSTRUMENTS)["state"] == "UNMAPPED"
    assert ev.map_contract(trade("BUY NIFTY 23200 PE 25 NOV @ 184 target 205 sl 160"), s.INSTRUMENTS)["state"] == "UNMAPPED"
    fut = ev.map_contract(trade("BUY ACMEBANK NOV FUT at 1510 target 1540 SL 1495"), s.INSTRUMENTS)
    assert fut["state"] == "UNMAPPED" and "future" in fut["reason"]


# ---- takeable ----

def test_takeable_compares_the_ask_with_their_entry_inside_the_allowed_slack():
    t = trade(s.IDEA_INDEX)
    now = s.at(9, 37)
    fresh = ev.takeable(t, quote(185, now - timedelta(seconds=5), ask=185.5), now)
    assert fresh["verdict"] == "TAKEABLE" and fresh["price"] == 185.5 and fresh["price_basis"] == "ask" and fresh["above_entry_pct"] == 0.82
    assert fresh["label"] == "AI"


def test_an_entry_that_has_moved_up_a_stop_already_hit_and_a_target_already_reached_are_told_apart():
    t, now = trade(s.IDEA_INDEX), s.at(9, 37)
    fresh = now - timedelta(seconds=2)
    assert ev.takeable(t, quote(195, fresh), now)["verdict"] == "ABOVE_ENTRY"
    assert ev.takeable(t, quote(158, fresh), now)["verdict"] == "STOP_PASSED"
    assert ev.takeable(t, quote(206, fresh), now)["verdict"] == "TARGET_PASSED"
    assert ev.takeable(t, quote(189.4, fresh), now)["verdict"] == "TAKEABLE"       # +2.93 %: inside the 3 % allowed
    assert ev.takeable(t, quote(190, fresh), now)["verdict"] == "ABOVE_ENTRY"      # +3.26 %


def test_the_slack_is_a_setting(monkeypatch):
    t, now = trade(s.IDEA_INDEX), s.at(9, 37)
    q = quote(190.0, now - timedelta(seconds=1))
    assert ev.takeable(t, q, now)["verdict"] == "ABOVE_ENTRY"       # +3.26 % against 184
    monkeypatch.setenv("AIAD_CHANNEL_TAKEABLE_SLACK_PCT", "5")
    assert ev.takeable(t, q, now)["verdict"] == "TAKEABLE"


def test_a_stale_quote_is_shown_with_its_age_and_is_never_called_takeable():
    t, now = trade(s.IDEA_INDEX), s.at(10, 30)
    stale = ev.takeable(t, quote(185, s.at(9, 37)), now)
    assert stale["verdict"] == "STALE" and stale["age_seconds"] == 3180.0 and "not live" in stale["words"] and stale["price"] == 185
    assert ev.takeable(t, {"timestamp": None, "leg": {"lastPrice": 185}}, now)["verdict"] == "STALE"


def test_no_quote_no_price_and_a_trigger_entry_claim_nothing():
    t, now = trade(s.IDEA_INDEX), s.at(9, 37)
    none = ev.takeable(t, None, now)
    assert none["verdict"] == "NO_QUOTE" and "price" not in none
    assert ev.takeable(t, {"timestamp": now.isoformat(), "leg": {"lastPrice": 0}}, now)["verdict"] == "NO_QUOTE"
    assert ev.takeable(trade(s.IDEA_TRIGGER), quote(100, now), now)["verdict"] == "TRIGGER"


# ---- our families ----

def test_our_families_near_the_post_are_the_same_underlying_within_the_window_with_their_record(monkeypatch):
    t = trade(s.IDEA_INDEX)
    readers = s.FakeReaders(None)
    near = ev.families_near(readers.ideas_of(None), t, readers.family_record())
    assert [(f["idea_id"], f["minutes_from_post"], f["same_side"]) for f in near] == [("x1", 4.0, True)]   # not OTHERCO, not 13:00
    rec = near[0]["record"]
    assert rec["trades"] == 1000 and rec["t1_rate"] == 0.3 and rec["ci95"] == [0.2724, 0.3291] and rec["label"] == "UNCALIBRATED"
    assert rec["measure"].startswith("first target before the stop")
    monkeypatch.setenv("AIAD_CHANNEL_FAMILY_WINDOW_MINUTES", "2")
    assert ev.families_near(readers.ideas_of(None), t, None) == []
    assert ev.our_record(None, "INDEX_BREAKOUT", "CE") is None


# ---- after the day ----

def test_after_the_day_our_bars_say_best_worst_first_event_and_the_result_at_their_exit():
    t = TradeBook()
    for p in s.day_posts()[:4]:
        t.apply(p)
    trade_ = t.trades["C20261119-101"]
    got = ev.after_day(trade_, s.index_option_bars())
    assert got["state"] == "OK" and got["first_event"] == "target_first" and got["entry_traded"] and got["through"] == "their exit"
    assert got["best"] == {"price": 210, "at": "2026-11-19T09:38+05:30", "pct": 14.13}
    assert got["worst"]["price"] == 183 and got["worst"]["pct"] == -0.54
    assert got["at_their_exit"] == {"close": 204.4, "pct": 11.09, "their_price_in_bar": True}
    assert got["open_vs_entry_pct"] == 0.0


def test_the_stop_first_when_it_is_touched_before_any_target_and_same_bar_when_both_are_in_one_minute():
    book = TradeBook()
    stock = book.apply(s.day_posts()[4]).trade
    assert ev.after_day(stock, s.stock_option_bars())["first_event"] == "stop_first"
    assert ev.after_day(stock, s.stock_option_bars())["open_vs_entry_pct"] == 4.84
    both = [s.Bar(s.at(10, 5), 24.8, 30, 17, 25)]
    assert ev.after_day(stock, both)["first_event"] == "same_bar"
    quiet = [s.Bar(s.at(10, 5), 24.8, 25, 24, 24.5)]
    assert ev.after_day(stock, quiet)["first_event"] == "neither"


def test_after_day_is_not_judged_for_a_trigger_entry_and_has_no_bars_says_so():
    assert ev.after_day(trade(s.IDEA_TRIGGER), s.index_option_bars())["state"] == "NOT_JUDGED"
    assert ev.after_day(trade(s.IDEA_INDEX), [])["state"] == "NO_BARS"
    before = [s.Bar(s.at(9, 0), 1, 1, 1, 1)]
    assert ev.after_day(trade(s.IDEA_INDEX), before)["state"] == "NO_BARS"


def test_candles_parse_as_kite_lists_or_dicts_and_bad_rows_are_dropped():
    rows = [["2026-11-19T09:36:00+0530", 1, 2, 0.5, 1.5, 10], {"time": "2026-11-19T09:37:00+05:30", "open": 1, "high": 3, "low": 1, "close": 2},
            ["not a time", 1, 2, 3, 4], ["2026-11-19T09:38:00+0530", "x", 2, 3, 4], None]
    bars = ev.bars_from_candles(rows)
    assert [(b.at.strftime("%H:%M"), b.h) for b in bars] == [("09:36", 2.0), ("09:37", 3.0)]


# ---- trend ----

def test_the_15_minute_trend_is_up_on_a_rising_underlying_down_on_a_falling_one_and_unknown_without_bars(clock):
    last = s.at(9, 36)
    up = s.underlying_bars_5m(clock, last)
    assert ev.trend_up(up, last, clock) is True
    down = [s.Bar(b.at, 40000 - b.o, 40000 - b.l, 40000 - b.h, 40000 - b.c) for b in up]
    assert ev.trend_up(down, last, clock) is False
    assert ev.trend_up(up[:30], last, clock) is None          # under 20 closed 15-minute bars
    assert ev.trend_up([], last, clock) is None


def test_only_closed_15_minute_bars_count(clock):
    last = s.at(9, 36)
    bars = s.underlying_bars_5m(clock, s.at(15, 0))
    with_late = ev.trend_up(bars, last, clock)
    assert with_late == ev.trend_up([b for b in bars if b.at + timedelta(minutes=5) <= last], last, clock)

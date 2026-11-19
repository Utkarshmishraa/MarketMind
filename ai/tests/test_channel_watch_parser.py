"""T-4238: the channel watch's message classification and the one record per trade life. Synthetic posts only (the formats
follow the audit's kinds; no real post is used)."""
from tests import channel_synth as s

from aiad.channel_watch.contracts import Post
from aiad.channel_watch.parser import Trade, TradeBook, parse


def test_an_idea_gives_contract_entry_targets_and_stop():
    p = parse(s.IDEA_INDEX)
    assert p.kind == "idea" and p.action == "BUY"
    c = p.contract
    assert (c.underlying, c.strike, c.side, c.month, c.expiry_day) == ("NIFTY", 23200.0, "CE", "NOV", 25)
    assert (p.entry_type, p.entry, p.targets, p.stop) == ("at_price", 184.0, [205.0, 220.0, 260.0], 160.0)
    assert p.flags == []


def test_the_month_may_come_before_the_strike_and_a_put_is_a_pe():
    p = parse("BUY ACMEBANK NOV 1500 PUT near 24.8 TGT 29, 34 stoploss 18")
    assert (p.contract.underlying, p.contract.strike, p.contract.side, p.contract.month) == ("ACMEBANK", 1500.0, "PE", "NOV")
    assert (p.entry, p.targets, p.stop) == (24.8, [29.0, 34.0], 18.0)


def test_numbered_targets_and_a_trigger_entry_are_read_as_what_they_are():
    p = parse("BUY NIFTY 23300 CE above 23280 T1 23350 T2 23400 SL 23220")
    assert p.entry_type == "trigger_above" and p.entry == 23280.0 and p.targets == [23350.0, 23400.0] and p.stop == 23220.0
    book = TradeBook()
    got = book.apply(Post("1", s.at(12, 0), "BUY NIFTY 23300 CE below 23280 T1 23250 SL 23330"))
    assert got.trade.entry_type == "trigger_below"
    assert "the entry is a trigger level, not a premium price" in got.trade.flags and not got.trade.priced


def test_an_idea_missing_its_numbers_is_flagged_not_guessed():
    p = parse("BUY NIFTY 23200 CE")
    assert p.kind == "idea" and p.entry is None and p.targets == [] and p.stop is None
    assert "incomplete: no entry, target or stop read" in p.flags
    only_stop = parse("BUY NIFTY 23200 CE SL 160")
    assert only_stop.entry is None and "no entry price read" in only_stop.flags


def test_a_future_is_kept_but_marked_as_having_no_option_evidence():
    p = parse("BUY ACMEBANK NOV FUT at 1510 target 1540 SL 1495")
    assert p.kind == "idea" and p.contract.side == "FUT" and p.contract.strike is None
    assert "future: no option evidence" in p.flags


def test_a_post_with_no_buy_or_sell_word_is_an_idea_only_when_it_has_targets_and_a_stop():
    assert parse("NIFTY 23200 CE at 184 target 205 sl 160").action is None
    assert "no BUY or SELL word: the direction is not stated" in parse("NIFTY 23200 CE at 184 target 205 sl 160").flags
    assert parse("NIFTY 23200 CE at 184").kind != "idea"


def test_a_watchlist_lists_its_contracts():
    p = parse(s.WATCHLIST)
    assert p.kind == "watchlist" and [(c.underlying, c.strike, c.side) for c in p.contracts] == [("NIFTY", 23200.0, "CE"), ("ACMEBANK", 1500.0, "PE")]


def test_updates_carry_their_kinds_price_and_stop():
    t1 = parse(s.UPDATE_T1)
    assert t1.kind == "update" and t1.event_kinds == ["target1", "sl_update", "book_partial"] and t1.price == 208.8
    assert t1.stop_to == "cost" and t1.target_n == 1
    assert parse("SL to 195").stop_to == 195.0
    assert parse("NIFTY 23200 CE SL hit").event_kinds == ["sl_hit"]
    assert parse("book profit at 204.4").event_kinds == ["book_profit"] and parse("book profit at 204.4").price == 204.4
    assert parse("exit at 190").event_kinds == ["book_final", "exit_price"] and parse("exit at 190").price == 190.0
    assert parse("exit at cost").event_kinds == ["exit_cost"]
    assert parse(s.UPDATE_EXIT_ALERT).event_kinds == ["exit_alert"]
    assert parse("exit now").event_kinds == ["book_final", "exit_plain"]
    assert parse("setup invalidated").event_kinds == ["invalid"]
    assert parse("hold").event_kinds == ["hold"] and parse("wait for entry").event_kinds == ["wait"]
    assert parse("entry activated").event_kinds == ["entry"]


def test_known_chatter_is_other_and_an_unknown_format_is_kept_raw_and_flagged():
    assert parse(s.CHATTER).kind == "other" and parse("").kind == "other"
    unknown = parse(s.GIBBERISH)
    assert unknown.kind == "unknown" and unknown.flags == ["format not recognised: kept raw"]


def test_a_trade_life_by_reply_gets_every_event_and_the_audit_outcome_name():
    book = TradeBook()
    for post in s.day_posts()[:4]:
        book.apply(post)
    trade = book.trades["C20261119-101"]
    assert trade.watch_time == s.at(9, 30)                                    # the watchlist before the idea
    assert [e["kinds"][0] for e in trade.events] == ["target1", "book_profit"]
    assert trade.target_hits == [{"n": 1, "time": "2026-11-19T09:38:00+05:30", "price": 208.8}]
    assert trade.partials[0]["price"] == 208.8 and trade.stop_updates[0]["to"] == "cost"
    assert trade.closed and trade.close_price == 204.4 and trade.outcome == "book profit"
    assert trade.claimed_first_booking == 208.8 and trade.claimed_points_final == 20.4


def test_an_update_is_linked_by_its_contract_or_its_single_open_underlying_else_it_stays_unlinked():
    book = TradeBook()
    book.apply(s.day_posts()[1])                                              # the NIFTY 23200 CE idea
    by_contract = book.apply(Post("9", s.at(9, 40), "NIFTY 23200 CE hold"))
    by_name = book.apply(Post("10", s.at(9, 41), "NIFTY wait"))
    by_underlying = book.apply(Post("12", s.at(9, 41), "NIFTY 23400 CE hold"))
    nothing = book.apply(Post("11", s.at(9, 42), "UNKNOWNCO 100 CE exit now"))
    assert (by_contract.linked_by, by_name.linked_by, by_underlying.linked_by) == ("contract", "name", "underlying")
    assert nothing.unlinked and nothing.trade is None and "update not linked to any trade" in nothing.flags


def test_the_same_post_twice_does_not_open_two_trades():
    book = TradeBook()
    idea = s.day_posts()[1]
    book.apply(idea)
    again = book.apply(idea)
    assert len(book.trades) == 1 and "post already applied" in again.flags


def test_outcome_names_follow_the_audit():
    def life(*texts):
        book = TradeBook()
        book.apply(Post("1", s.at(10, 0), "BUY ACMEBANK 1500 PE @ 24.8 target 29 sl 18"))
        for i, t in enumerate(texts, 2):
            book.apply(Post(str(i), s.at(10, i), t, reply_to="1"))
        return next(iter(book.trades.values()))
    assert life().outcome == "no closing post"
    assert life("book partial at 27").outcome == "partial only"
    assert life("target 1 achieved at 29").outcome == "target 1"
    assert life("exit at 22").outcome == "exit at price"
    assert life("exit now").outcome == "exit without price"
    assert life("exit alert").outcome == "exit alert (no price)" and not life("exit alert").closed
    assert life("SL hit").outcome == "stop hit"
    assert life("exit at cost").outcome == "cost exit"
    assert life("book partial at 27", "exit at cost").outcome == "partial then cost exit"
    assert life("invalidated").outcome == "invalidated"


def test_a_trade_survives_a_round_trip_through_its_dict_so_the_store_can_reload_it():
    book = TradeBook()
    for post in s.day_posts()[:4]:
        book.apply(post)
    trade = book.trades["C20261119-101"]
    again = Trade.from_dict(trade.to_dict())
    assert again.to_dict() == trade.to_dict() and again.closed


def test_an_edited_idea_changes_the_trades_levels_and_an_edited_update_rebuilds_its_life():
    book = TradeBook()
    for post in s.day_posts()[:4]:
        book.apply(post)
    trade = book.trades["C20261119-101"]
    fixed = Post("101", s.at(9, 36), "BUY NIFTY 23200 CE 25 NOV @ 186\nTarget: 206 / 221\nStop Loss: 161")
    got = book.edit(fixed)
    assert (trade.entry, trade.targets, trade.stop) == (186.0, [206.0, 221.0], 161.0) and "edited by the channel" in got.flags
    assert trade.closed and trade.close_price == 204.4                                        # the life so far is kept
    book.edit(Post("103", s.at(9, 50), "NIFTY 23200 CE exit at cost", reply_to="101"))        # 'book profit at 204.4' became a cost exit
    assert trade.outcome == "partial then cost exit" and trade.close_price is None and trade.closed
    book.edit(Post("102", s.at(9, 38), "NIFTY 23200 CE hold", reply_to="101"))                # the target hit was a mistake
    assert trade.target_hits == [] and trade.partials == [] and trade.stop_updates == []
    assert book.edit(Post("999", s.at(9, 0), "x")) is None                                    # a post that belongs to no trade
    gone = book.edit(Post("101", s.at(9, 36), "never mind"))
    assert "edited: the post no longer reads as an idea" in gone.flags and trade.entry == 186.0

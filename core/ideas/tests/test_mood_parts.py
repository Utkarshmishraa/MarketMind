"""T-3747 / T-3748: the market mood's parts and label pin their definitions (fixture chains, quotes and news)."""
from __future__ import annotations

import pytest

from ideas import market_context as mc
from ideas.mood import compose as comp
from ideas.mood import config as mood_config
from ideas.mood import parts as P

CFG = mood_config.load()


def leg(oi, chg=0, vol=0, iv=None, prem=None):
    return {"openInterest": oi, "changeinOpenInterest": chg, "totalTradedVolume": vol, "impliedVolatility": iv,
            "change": prem}


def chain(rows):
    return {"strikes": [{"strikePrice": k, "CE": ce, "PE": pe} for k, ce, pe in rows]}


# 5 strikes, ATM 100: call OI highest at 110, put OI highest at 90
CHAIN = chain([
    (90, leg(100, 10, 50, 22.0, -1), leg(900, 300, 400, 26.0, -2)),
    (95, leg(200, 20, 80, 20.0, -1), leg(500, 200, 300, 24.0, -1)),
    (100, leg(400, 30, 200, 18.0, -1), leg(400, 100, 250, 20.0, -1)),
    (105, leg(600, 40, 150, 17.0, -1), leg(200, 10, 90, 19.0, -1)),
    (110, leg(800, 50, 90, 16.0, -1), leg(100, 5, 40, 18.0, -1)),
])


def test_pcr_by_oi_and_by_volume_are_named_ratios_over_all_strikes():
    rows = P.strike_rows(CHAIN)
    assert P.pcr_oi(rows) == round(2100 / 2100, 3) == 1.0
    assert P.pcr_volume(rows) == round(1080 / 570, 3)
    assert P.pcr_oi([]) is None


def test_oi_change_near_money_tilt_and_window():
    rows = P.strike_rows(CHAIN)
    one = P.oi_change_near_money(rows, 100, 1)   # strikes 95, 100, 105
    assert one == {"call_oi_added": 90, "put_oi_added": 310, "strikes": 3, "tilt_pct": round(220 / 400 * 100, 1)}
    assert P.oi_change_near_money(rows, None, 1) is None


def test_walls_and_their_shift():
    rows = P.strike_rows(CHAIN)
    w = P.walls(rows)
    assert w == {"call_wall": 110, "put_wall": 90}
    assert P.wall_shift(w, {"call_wall": 105, "put_wall": 95}) == {"call_wall": 5.0, "put_wall": -5.0}
    assert P.wall_shift(w, None) is None


def test_atm_iv_is_the_mean_of_both_legs_and_skew_matches_distance():
    rows = P.strike_rows(CHAIN)
    assert P.atm_iv(rows, 100) == 19.0
    assert P.atm_iv(rows, 101) == 19.0          # ATM snaps to the nearest strike
    assert P.skew(rows, 100, 2) == round(26.0 - 16.0, 2)   # put IV at 90 minus call IV at 110
    assert P.skew(rows, 100, 3) is None         # outside the served strikes: no reading, never a guess


def test_iv_rank_floor_says_not_enough_data():
    short = P.iv_rank(20.0, [10.0] * 19, min_sessions=20, lookback=252)
    assert short["status"] == P.NOT_ENOUGH_DATA and short["sessions"] == 19 and short["rank"] is None
    full = P.iv_rank(20.0, [10.0, 30.0] * 10, min_sessions=20, lookback=252)
    assert full["status"] == P.OK and full["rank"] == 50.0 and full["percentile"] == 50.0
    assert P.iv_rank(20.0, list(range(1, 300)), 20, 252)["sessions"] == 252   # the lookback caps the history


@pytest.mark.parametrize("price,oi,cls", [(1, 1, "LONG_BUILDUP"), (-1, 1, "SHORT_BUILDUP"),
                                          (1, -1, "SHORT_COVERING"), (-1, -1, "LONG_UNWINDING"), (0, 1, None)])
def test_buildup_classes_from_price_change_and_oi_change(price, oi, cls):
    assert mc.classify_buildup(price, oi) == cls


def test_max_pain_is_the_least_writer_payout_strike():
    assert mc.max_pain(CHAIN) == 100


def test_positioning_votes_and_reading():
    rows_atm = 100
    buildup = mc.atm_buildup(CHAIN, rows_atm, {"buildup": {"atm_strikes_each_side": 2}})
    # every premium fell and OI rose on both sides: calls short build-up (bearish), puts short build-up (bullish)
    assert buildup["ce"]["class"] == "SHORT_BUILDUP" and buildup["pe"]["class"] == "SHORT_BUILDUP"
    part = P.positioning(CHAIN, rows_atm, CFG, pcr_bias="BULLISH", buildup=buildup, max_pain=100,
                         iv_history=[18.0] * 30, opening_walls={"call_wall": 105, "put_wall": 90})
    assert part["status"] == P.OK
    assert part["facts"]["votes"] == {"pcr": 1, "call_buildup": -1, "put_buildup": 1, "oi_tilt": 1}
    assert part["reading"] == 1                         # 2 votes: lean (>= 1), below strong (3)
    assert part["facts"]["walls_shift_since_open"] == {"call_wall": 5.0, "put_wall": 0.0}
    assert part["facts"]["pcr_window"].startswith("all strikes")
    missing = P.positioning({"strikes": []}, 100, CFG, pcr_bias=None, buildup=None)
    assert missing["status"] == P.UNAVAILABLE and missing["reading"] is None


def test_t4032_a_chain_nobody_traded_or_holds_has_no_positioning_reading():
    """Live 19 Nov 2026 09:30: NIFTY Next 50's chain had open interest (put-call ratio 0.274) but no contract traded and
    no change in open interest, and voted 'put-call ratio 0.274 leans down'; SENSEX 50's had no open interest at all
    and read 'option positioning is balanced' (status OK). Old code: both OK with a reading."""
    untraded = chain([(k, leg(1000, 0, 0, 20.0, 0), leg(274, 0, 0, 21.0, 0)) for k in (90, 95, 100, 105, 110)])
    part = P.positioning(untraded, 100, CFG, pcr_bias="BEARISH", buildup=None, source="recorded option chain")
    assert part["status"] == P.UNAVAILABLE and part["reading"] is None
    assert part["reason"] == ("no call or put of the served option chain has traded in the session it shows, so its open positions are not "
                              "read as positioning")
    assert part["facts"] == {"call_oi": 5000, "put_oi": 1370, "calls_traded": 0, "puts_traded": 0}
    assert comp.compose([part, p("breadth", -1), p("news", -1)], CFG)["against"] == []   # no vote of its own remains
    one_side = chain([(k, leg(1000, 0, 5, 20.0, 0), leg(274, 0, 0, 21.0, 0)) for k in (95, 100, 105)])
    assert P.positioning(one_side, 100, CFG, pcr_bias=None, buildup=None)["reason"].startswith("no put of the served")
    empty = chain([(k, leg(0, 0, 0, 14.0, 0), leg(None, None, None, 14.5, 0)) for k in (95, 100, 105)])
    none = P.positioning(empty, 100, CFG, pcr_bias=None, buildup=None)
    assert none["status"] == P.UNAVAILABLE and none["reading"] is None
    assert none["reason"] == "the served option chain holds no open positions on either side, so there is no option positioning to read"
    assert P.positioning(CHAIN, 100, CFG, pcr_bias="BULLISH", buildup=None)["status"] == P.OK   # a traded chain still reads


def q(sym, last, prev, opened=None, vwap=None, high=None, low=None):
    return {"symbol": sym, "last_price": last, "close": prev, "open": opened or prev, "average_price": vwap,
            "high": high or max(last, prev), "low": low or min(last, prev)}


def test_breadth_counts_thrust_and_divergence():
    rows = [q(f"S{i}", 101, 100, vwap=100) for i in range(9)] + [q("D", 99, 100, vwap=100)]
    b = P.breadth(rows, CFG, basis="NIFTY 50 constituents", index_change_pct=-0.5)
    f = b["facts"]
    assert (f["advancers"], f["decliners"], f["names"]) == (9, 1, 10)
    assert f["share_above_vwap_pct"] == 90.0 and f["thrust"] == "UP"
    assert f["divergence"] == "index down while most names rise"
    assert b["reading"] == 2 and f["at_day_high"] == 9
    few = P.breadth(rows[:3], CFG, basis="x")
    assert few["status"] == P.NOT_ENOUGH_DATA and few["reading"] is None


def test_volatility_rising_vix_leans_bearish():
    v = P.volatility({"current": 15.0, "percent_change": 9.0}, CFG, realised={"annualised_pct": 12.0, "state": "OK"},
                     implied=14.0)
    assert v["reading"] == -2 and v["facts"]["implied_minus_realised"] == 2.0
    assert P.volatility({"current": 15.0, "percent_change": -4.0}, CFG)["reading"] == 1
    assert P.volatility(None, CFG)["status"] == P.UNAVAILABLE


def test_cue_counts_only_for_today_inside_its_window():
    gift = {"status": "OK", "implied_gap_pct": -0.9, "target_session": "2026-11-16"}
    assert P.cues(gift, CFG, today="2026-11-16", in_window=True)["reading"] == -2
    late = P.cues(gift, CFG, today="2026-11-16", in_window=False)
    assert late["reading"] is None and "first hour" in late["reason"]
    assert P.cues(gift, CFG, today="2026-11-17", in_window=True)["status"] == P.UNAVAILABLE


def test_cue_after_the_open_names_why_it_is_not_counted():
    """T-3879: 17 Nov 11:12 IST the header showed GIFT Nifty live while the cue said 'no GIFT NIFTY estimate was read
    for today'. After the open market-data's estimate is of the next open (here NO_QUOTE for 18 Nov, its real shape)."""
    gift = {"status": "NO_QUOTE", "reason": "no GIFT NIFTY quote recorded for the 2026-11-18 open",
            "target_session": "2026-11-18", "live": {"state": "LIVE", "ltp": 25476.5}}
    cue = P.cues(gift, CFG, today="2026-11-17", in_window=True)
    assert cue["status"] == P.UNAVAILABLE and cue["reading"] is None
    assert "next open (2026-11-18)" in cue["reason"] and "no longer served" in cue["reason"]
    assert "was read for today" not in cue["reason"]


def test_cue_with_no_estimate_for_today_gives_market_data_reason():
    gift = {"status": "NO_BASIS", "reason": "no GIFT price at the 2026-11-16 NSE close (basis unknown)",
            "target_session": "2026-11-17"}
    cue = P.cues(gift, CFG, today="2026-11-17", in_window=False)
    assert cue["status"] == P.UNAVAILABLE
    assert cue["reason"] == ("no GIFT NIFTY estimate for today's open: no GIFT price at the 2026-11-16 NSE close "
                             "(basis unknown)")


def story(main, mentions=(), event="RESULTS", tone="POSITIVE", category="COMPANY"):
    return {"symbols": list(main), "mentions": list(mentions),
            "marks": {"event_type": event, "sentiment": tone, "category": category}}


def test_news_counts_main_subject_only():
    items = [story(["TCS"]), story(["TCS"], tone="NEGATIVE", event="ORDER_WIN"), story(["INFY"], mentions=["TCS"]),
             story([], category="MACRO", event="MONETARY_POLICY", tone="UNKNOWN")]
    c = P.news_counts(items, "TCS")
    assert c["stories"] == 2 and c["mentions_only"] == 1
    assert c["by_class"] == {"ORDER_WIN": 1, "RESULTS": 1} and c["tone"]["POSITIVE"] == 1
    assert P.news_counts(items)["stories"] == 4
    part = P.news(P.news_counts([story(["TCS"])] * 4, "TCS"), CFG, window_hours=24, scope="x")
    assert part["reading"] == 2
    assert P.news(None, CFG, window_hours=24, scope="x")["status"] == P.UNAVAILABLE
    # T-4055: one story is "1 story", never "1 stories" (live 19 Nov 2026)
    one = P.news(P.news_counts([story(["TCS"])], "TCS"), CFG, window_hours=24, scope="x")
    assert one["reason"].startswith("1 story in 24 h:") and part["reason"].startswith("4 stories in 24 h:")


def test_price_part_needs_the_vwap_side_to_agree():
    assert P.price({"last_price": 102, "open": 100, "average_price": 101}, CFG)["reading"] == 2
    assert P.price({"last_price": 101, "open": 100, "average_price": 101.5}, CFG)["reading"] == 0
    assert P.price(None, CFG)["status"] == P.UNAVAILABLE


def p(key, reading):
    return P.part(key, reading, "r") if reading is not None else P.missing(key, "no data")


def test_label_composition_and_not_enough_data():
    strong = comp.compose([p("positioning", 2), p("breadth", 2), p("volatility", 1)], CFG)
    assert strong["label"] == comp.STRONG_BULL and strong["drivers"] == ["Option positioning", "Breadth", "Volatility"]
    bear = comp.compose([p("positioning", -1), p("breadth", -1), p("news", 1)], CFG)
    assert bear["label"] == "Bearish, mixed" and bear["label_word"] == comp.BEAR and bear["against"] == ["News flow"]
    mixed = comp.compose([p("positioning", 1), p("breadth", -1)], CFG)
    assert mixed["label"] == comp.MIXED
    quiet = comp.compose([p("positioning", 0), p("breadth", 0)], CFG)
    assert quiet["label"] == comp.QUIET
    none = comp.compose([p("positioning", 1), p("breadth", None), p("news", None)], CFG)
    assert none["label"] == comp.NO_DATA and none["confidence"] == "1 of 3 parts" and none["score"] is None
    assert strong["status"] == "UNCALIBRATED" and strong["information_only"] is True
    assert comp.chip_text({**bear, "confidence": "4 of 6 parts"}) == "Market mood: Bearish, mixed · 4 of 6 parts"


def test_no_number_of_the_label_lives_in_code(tmp_path):
    """The cut-offs come from config: a changed file changes the label."""
    import yaml
    data = yaml.safe_load(mood_config.CONFIG_PATH.read_text(encoding="utf-8"))
    data["label"]["lean_at"] = 2.5
    data["label"]["strong_at"] = 3.0
    path = tmp_path / "mood.yaml"
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    cfg = mood_config.load(path)
    assert comp.compose([p("positioning", 2), p("breadth", 2)], cfg)["label"] == comp.QUIET
    with pytest.raises(mood_config.MoodConfigError):
        bad = tmp_path / "bad.yaml"
        bad.write_text("weights: {}\n", encoding="utf-8")
        mood_config.load(bad)


def test_c4_breadth_says_which_reference_price_it_used():
    with_vwap = [q(f"S{i}", 101, 100, vwap=100) for i in range(10)]
    no_vwap = [q(f"S{i}", 101, 100) for i in range(10)]
    mixed = with_vwap[:6] + no_vwap[6:]
    assert "above the day's average price" in P.breadth(with_vwap, CFG, basis="x")["reason"]
    assert P.breadth(no_vwap, CFG, basis="x")["facts"]["reference"] == "the open"
    assert "(4 by the open" in P.breadth(mixed, CFG, basis="x")["reason"]

# ── T-3834 (owner 17 Nov 2026, MIDCPNIFTY 14375 CE: "still says bullish") ─────────────────────────────────────────────

def test_t3834_a_score_of_plus_one_of_two_is_bullish_not_strongly_bullish():
    """Old: strong_at 1.0 made +1.00 (the middle of the positive half) 'Strongly bullish'."""
    mid = comp.compose([p("positioning", 1), p("breadth", 1)], CFG)
    assert mid["score"] == 1.0 and mid["label"] == comp.BULL
    near_end = comp.compose([p("positioning", 2), p("breadth", 2), p("volatility", 1)], CFG)   # +1.80
    assert near_end["label"] == comp.STRONG_BULL
    assert comp.word(1.49, CFG) == comp.BULL and comp.word(-1.5, CFG) == comp.STRONG_BEAR and comp.word(0.2, CFG) is None


def test_t3834_a_vote_against_inside_a_part_is_listed_as_dissent():
    """Old: the put-call ratio voted down inside option positioning and ``against`` was empty."""
    pos = P.part("positioning", 1, "r", facts={"votes": {"pcr": -1, "call_buildup": 1, "put_buildup": 1, "oi_tilt": 1}})
    mood = comp.compose([pos, p("breadth", 2), p("volatility", 0), p("news", 0)], CFG)
    assert mood["against"] == ["put-call ratio (in option positioning)"]
    assert mood["label"] == comp.BULL and mood["mixed"] is False    # a vote inside a part is listed, not a split
    split = comp.compose([pos, p("breadth", 2), p("news", -1)], CFG)
    assert split["label"] == "Bullish, mixed" and split["tone"] == "info"
    assert split["against"] == ["News flow", "put-call ratio (in option positioning)"]


def test_every_part_counts_at_its_config_weight_and_the_not_this_line():
    """T-3748: a part's own ``weight`` (the half-weight whole-market stand-in for an index's breadth) is gone: an
    index's breadth is its own companies' at the config weight, or it has no reading."""
    stand_in = {**p("breadth", 2), "weight": 0.5}
    mood = comp.compose([p("positioning", 1), stand_in, p("volatility", 0), p("news", 0)], CFG)
    assert mood["score"] == round((1 + 1.0 * 2) / (1 + 1.0 + 0.5 + 0.5), 2) == 1.0
    assert mood["not_this"] == "The market's day so far, not this contract. Not measured against outcomes yet."
    assert all(len(s.strip()) < 100 for s in mood["not_this"].split("."))


def test_t3834_an_old_record_row_is_read_by_its_raw_score():
    """The record keeps the raw score: a row stored 'Strongly bullish' at +1.00 counts as 'Bullish' today."""
    assert comp.word_for(1.0, "Strongly bullish", CFG) == comp.BULL
    assert comp.word_for(0.1, "Mixed", CFG) == comp.MIXED and comp.word_for(None, "Not enough data", CFG) == comp.NO_DATA
    assert comp.word_for(0.5, "Bullish, mixed", CFG) == comp.BULL

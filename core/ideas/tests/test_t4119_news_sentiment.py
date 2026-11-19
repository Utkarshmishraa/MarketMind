"""T-4119 (owner 19 Nov 2026: use the new sources of information to verify and understand the market's sentiment around the
technical ideas): the Drishti news-flow lines and company facts on an idea card (ideas/news_sentiment.py), the same
sentence in a sent alert's evidence line (ideas/alerts/news_context.view), and the provider's sentiment as a labelled part
of the market mood (ideas/mood/parts.sentiment). The AI service's answers are SIMULATED (stubbed reads, fixed numbers and
times); no network, no Kite, no orders. Fails on the old code: no such module, line or part.
"""
from __future__ import annotations

import asyncio

import pytest

from ideas import news_sentiment as ns
from ideas.alerts import news_context
from ideas.mood import compose as comp, config as mood_config, parts as P
from shared.contracts.ideas_params import load_params

CFG = {"window_days": 3, "refresh_seconds": 300, "facts_days": 14}


def value(state: str, mean: float | None = -0.005, n: int = 61, sessions: int = 25) -> dict:
    return {"state": state, "word": ns.STATE_WORDS[state], "mean": mean, "n": n, "sessions": sessions}


def record(negative: str = "EDGE", positive: str = "EARLY") -> dict:
    return {"state": "READY", "values": {"negative": value(negative), "positive": value(positive, 0.004, 185, 5)}}


def read(lean="negative", stories=4, strong=True, neg=4, pos=0, score=-1.0) -> dict:
    return {"stories": stories, "counts": {"positive": pos, "negative": neg, "neutral": stories - pos - neg},
            "lean": lean, "strong": strong, "weighted_score": score, "newest_at": "2026-11-19T12:00:00+00:00",
            "text": f"{stories} stories in 3 days: {neg} negative, newest 2 h ago"}


FACTS = {"result": {"kind": "RESULT", "at": "2026-11-13T11:00:00+00:00", "days_ago": 6, "quarter": "Q2 FY27",
                    "text": "Revenue up 20% YoY; PAT up 15% YoY."},
         "concall": {"kind": "CONCALL", "at": "2026-11-17T10:00:00+00:00", "days_ago": 2,
                     "text": "Q2 FY27 management call: 6 positive and 5 negative points"},
         "announcements": [{"at": "2026-11-17T08:00:00+00:00", "days_ago": 2, "category": "Buyback", "important": True},
                           {"at": "2026-11-18T08:00:00+00:00", "days_ago": 1, "category": "Credit Rating", "important": False}],
         "block_deals": [{"at": "2026-11-17T09:37:00+00:00", "days_ago": 2, "text": "11,054,203 shares at Rs 161.44"},
                         {"at": "2026-11-16T09:37:00+00:00", "days_ago": 3, "text": "5 shares"}]}


def block(**over) -> dict:
    return {"read": read(), "facts": FACTS, "record": record(), **over}


# ---- the settings ----

def test_the_shipped_setting_is_read_and_a_bad_one_gives_no_lines():
    assert ns.settings(load_params()) == CFG
    assert ns.settings({"news_sentiment": {"window_days": 0, "refresh_seconds": 300, "facts_days": 14}}) is None
    assert ns.settings({"news_sentiment": {"window_days": 3, "refresh_seconds": 10, "facts_days": 14}}) is None
    assert ns.settings({}) is None


# ---- the sentences ----

def test_a_stocks_news_flow_is_said_with_what_the_labels_measured_so_far():
    got = ns.build(-1, block(), 14)
    assert got["text"] == ("News on this name: 4 stories in 3 days: 4 negative, newest 2 h ago · Negative labels so far: "
                           "-0.50 % next session against the market (n 61, 25 sessions): measured edge")
    assert got["against"] is None and got["disagrees"] is False and got["tone"] == "info" and got["lean"] == "negative"
    early = ns.build(-1, block(record=record(negative="EARLY")), 14)["text"]
    assert early.endswith("(n 61, 25 sessions): no measured edge yet (too early to judge)")
    assert ns.build(-1, block(record=record(negative="NO_EDGE")), 14)["text"].endswith(": no measured edge")
    none_kept = ns.build(-1, block(record={"state": "NONE", "values": {"positive": {"state": "NONE"}, "negative": {"state": "NONE"}}}), 14)
    assert none_kept["text"].endswith("· Negative drishti labels: no record kept yet")
    mixed = ns.build(-1, block(read=read(lean="mixed", strong=False, neg=2, pos=2)), 14)["text"]
    assert mixed.endswith("· Drishti labels: no clear lean")


def test_against_the_news_flow_needs_strong_recent_news_the_other_way_and_a_measured_edge():
    got = ns.build(1, block(), 14)                                    # a bullish idea, strong negative news, negative edge
    assert got["against"] == "Against the news flow: 4 of 4 recent stories negative" and got["tone"] == "act"
    assert "(against this side)" in got["text"] and got["disagrees"] is True
    unmeasured = ns.build(1, block(record=record(negative="EARLY")), 14)
    assert unmeasured["against"] is None and unmeasured["disagrees"] is True and "(against this side)" in unmeasured["text"]
    weak = ns.build(1, block(read=read(strong=False, neg=3, pos=1, score=-0.5)), 14)
    assert weak["against"] is None and weak["disagrees"] is True
    assert ns.build(-1, block(), 14)["against"] is None               # the same news backs a bearish idea
    assert ns.build(None, block(), 14)["against"] is None and ns.build(None, block(), 14)["disagrees"] is False
    positive = ns.build(-1, block(read=read(lean="positive", neg=0, pos=4, score=1.0), record=record(positive="EDGE")), 14)
    assert positive["against"] == "Against the news flow: 4 of 4 recent stories positive"


def test_recent_company_facts_and_the_cards_event_window_are_lines_and_old_ones_are_left_out():
    got = ns.build(1, block(), 14, event="Results of INFY on 2026-11-28")
    assert got["lines"] == [
        "Results out 13 Nov (Q2 FY27): Revenue up 20% YoY; PAT up 15% YoY.",
        "Q2 FY27 management call: 6 positive and 5 negative points (17 Nov)",
        "Block deal 17 Nov: 11,054,203 shares at Rs 161.44 (+1 more)",
        "Filing 17 Nov: Buyback",
        "Event due: Results of INFY on 2026-11-28"]
    short = ns.build(1, block(), 3)["lines"]                          # facts_days 3: the 6-day-old result is not "recent"
    assert not any(x.startswith("Results out") for x in short) and any(x.startswith("Block deal") for x in short)
    only_facts = ns.build(1, {"read": read(stories=0, neg=0), "facts": FACTS, "record": record()}, 14)
    assert only_facts["text"] is None and len(only_facts["lines"]) == 4
    assert ns.build(1, {"read": None, "facts": None, "record": None}, 14) is None
    assert ns.build(1, None, 14) is None


def test_the_alert_sentence_is_the_same_words_and_empty_without_a_story():
    assert ns.alert_words(block(), 1).startswith("Against the news flow: 4 of 4 recent stories negative · News on this name:")
    assert ns.alert_words(block(), -1).startswith("News on this name: 4 stories in 3 days")
    assert ns.alert_words({"read": read(stories=0, neg=0), "facts": None, "record": record()}, 1) is None
    assert ns.alert_words(None, 1) is None


# ---- the cards ----

def card(symbol: str, option_type: str | None = None, **over) -> dict:
    contract = {"underlying": symbol, **({"option_type": option_type} if option_type else {})}
    return {"event_id": f"E-{symbol}", "status": "PENDING_APPROVAL",
            "payload": {"idea_id": f"I-{symbol}", "event_type": "ACTIVATED", "kind": "OPTION" if option_type else "EQUITY",
                        "symbol": symbol, "contract": contract, **({"side": "BUY"} if not option_type else {})}, **over}


def test_a_stock_card_gets_the_fact_by_the_ideas_direction_and_an_index_or_test_card_none():
    held = {"INFY": block(), "TCS": block(read=read(lean="positive", neg=0, pos=4, score=1.0))}
    items = [card("INFY", "CE"), card("INFY", "PE"), card("TCS", "CE"), card("NIFTY", "CE"), card("INFY", "CE", test=True),
             card("WIPRO", "CE")]
    assert ns.mark_with(items, held, CFG) == 3
    bullish_on_bad_news, bearish_on_bad_news, bullish_on_good = items[0][ns.KEY], items[1][ns.KEY], items[2][ns.KEY]
    assert bullish_on_bad_news["against"] and not bearish_on_bad_news["against"] and not bullish_on_good["against"]
    assert ns.KEY not in items[3] and ns.KEY not in items[4] and ns.KEY not in items[5]   # index / test / no read
    items[0]["event_check"] = {"state": "EVENT_IN_WINDOW", "detail": "Results of INFY on 2026-11-28"}
    ns.mark_with(items, held, CFG)
    assert items[0][ns.KEY]["lines"][-1] == "Event due: Results of INFY on 2026-11-28"
    ns.mark_with(items, None, CFG)                                  # an unreadable answer: every line is cleared
    assert not any(ns.KEY in i for i in items)


def test_the_lines_never_change_the_desk_verdict():
    from ideas.ideas import desk_action
    plain, labelled = card("INFY", "CE"), card("INFY", "CE")
    ns.mark_with([labelled], {"INFY": block()}, CFG)
    assert ns.KEY in labelled and desk_action.verdict(plain, "items") == desk_action.verdict(labelled, "items")


def test_the_desk_row_carries_a_chip_only_against_the_flow_and_the_lines_apart_from_its_five():
    from ideas import desk_view_facts as facts_view
    from ideas.desk_view_words import plain as plain_words
    item = card("INFY", "CE")
    ns.mark_with([item], {"INFY": block()}, CFG)
    got = facts_view.extras(item, "stock_option", False, None, plain_words)
    assert {"text": "Against the news flow", "tone": "act"}.items() <= next(c for c in got["chips"] if c["text"] == "Against the news flow").items()
    assert got["news_sentiment"]["against"] is True and got["news_sentiment"]["lines"][0].startswith("Against the news flow")
    assert any(x.startswith("News on this name:") for x in got["news_sentiment"]["lines"])
    calm = card("INFY", "PE")
    ns.mark_with([calm], {"INFY": block()}, CFG)
    quiet = facts_view.extras(calm, "stock_option", False, None, plain_words)
    assert not any(c["text"] == "Against the news flow" for c in quiet["chips"]) and quiet["news_sentiment"]["against"] is False
    assert "news_sentiment" not in facts_view.extras(card("INFY", "CE"), "stock_option", False, None, plain_words)


# ---- the AI service's read: one request, cached, never waiting ----

@pytest.fixture(autouse=True)
def fresh_state(monkeypatch):
    monkeypatch.setattr(ns, "_state", {"names": {}, "facts": {}, "at": {}, "tried": {}, "record": None})
    monkeypatch.setattr(ns, "_lock", None)


def body_for(symbols):
    return {"names": {s: read() for s in symbols}, "facts": {s: FACTS for s in symbols}, "record": record()}


def test_the_read_asks_once_for_the_symbols_older_than_the_refresh_and_keeps_the_answer():
    asked: list = []

    async def fetch(symbols, days):
        asked.append((list(symbols), days))
        return body_for(symbols)
    got = asyncio.run(ns.reads(CFG, ["INFY", "TCS"], 1000.0, fetch))
    assert asked == [(["INFY", "TCS"], 3)] and got["INFY"]["read"]["stories"] == 4 and got["INFY"]["record"]["state"] == "READY"
    asyncio.run(ns.reads(CFG, ["INFY", "TCS"], 1100.0, fetch))
    assert len(asked) == 1                                           # inside the refresh: nothing asked
    asyncio.run(ns.reads(CFG, ["INFY", "TCS", "SBIN"], 1200.0, fetch))
    assert asked[1] == (["SBIN"], 3)                                 # only the name not held is asked
    asyncio.run(ns.reads(CFG, ["INFY"], 1400.0, fetch))
    assert asked[2] == (["INFY"], 3)                                 # past 300 s: asked again


def test_a_failed_read_is_retried_once_per_period_and_the_last_answer_is_held_two_periods():
    calls = {"n": 0, "ok": True}

    async def fetch(symbols, days):
        calls["n"] += 1
        return body_for(symbols) if calls["ok"] else None
    assert asyncio.run(ns.reads(CFG, ["INFY"], 1000.0, fetch))["INFY"]["read"]["stories"] == 4
    calls["ok"] = False
    assert asyncio.run(ns.reads(CFG, ["INFY"], 1350.0, fetch))["INFY"]["read"]["stories"] == 4   # failed: the old answer is held
    assert asyncio.run(ns.reads(CFG, ["INFY"], 1400.0, fetch))["INFY"]["read"]["stories"] == 4   # not asked again within the period
    assert calls["n"] == 2
    assert asyncio.run(ns.reads(CFG, ["INFY"], 1700.0, fetch)) == {}                              # older than two periods: dropped

    async def broken(symbols, days):
        raise RuntimeError("down")
    assert asyncio.run(ns.reads(CFG, ["TCS"], 5000.0, broken)) == {}


# ---- the sent alert's evidence line ----

def test_a_sent_alerts_evidence_line_carries_the_news_flow_known_when_it_was_sent():
    drishti = {"read": read(), "facts": FACTS, "record": record(), "label": "Provider label, context not a signal"}
    rows = [{"phase": "AT_SEND", "read_for": "2026-11-19T09:20:00+00:00", "read_at": "2026-11-19T09:20:01+00:00",
             "label": "NO_RELEVANT_NEWS", "labels": ["NO_RELEVANT_NEWS"], "store_status": "OK", "words": "",
             "context": {"labels": ["NO_RELEVANT_NEWS"], "events": [], "drishti": drishti}}]
    bullish = news_context.view(rows, {"direction": 1})
    assert bullish["text"].startswith("No linked news · Against the news flow: 4 of 4 recent stories negative · News on this name:")
    assert bullish["sentiment"].startswith("Against the news flow")
    bearish = news_context.view(rows, {"direction": -1})
    assert "Against the news flow" not in bearish["text"] and "News on this name: 4 stories in 3 days" in bearish["text"]
    plain = news_context.view([{**rows[0], "context": {"labels": ["NO_RELEVANT_NEWS"], "events": [], "drishti": None}}],
                              {"direction": 1})
    assert plain["text"] == "No linked news" and plain["sentiment"] is None


# ---- the mood part ----

def mood_cfg() -> dict:
    return mood_config.load()


def reads_body(lean="negative", stories=4, strong=True, neg=4, pos=0, score=-1.0, rec=None) -> dict:
    one = read(lean, stories, strong, neg, pos, score)
    return {"names": {"INFY": one}, "aggregate": {**one, "names_asked": 50, "names_with_news": 9}, "record": rec or record()}


def test_the_sentiment_part_is_shown_always_and_counted_only_with_a_measured_edge():
    cfg = mood_cfg()
    edge = P.sentiment(reads_body(), cfg, symbol="INFY", index=False)
    assert edge["key"] == "sentiment" and edge["name"] == "News sentiment (provider)" and edge["status"] == P.OK
    assert edge["reading"] == -2 and edge["facts"]["measured_state"] == "EDGE" and edge["facts"]["stories"] == 4
    assert edge["reason"].startswith("4 stories in 3 days: 4 negative, newest 2 h ago (INFY): Negative labels so far:")
    early = P.sentiment(reads_body(rec=record(negative="EARLY")), cfg, symbol="INFY", index=False)
    assert early["reading"] is None and early["status"] == P.NOT_ENOUGH_DATA and early["facts"]["lean"] == "negative"
    assert early["reason"].endswith("no measured edge yet (too early to judge); shown, not counted")
    mid = P.sentiment(reads_body(neg=3, pos=1, score=-0.5, strong=False), cfg, symbol="INFY", index=False)
    assert mid["reading"] == -1                                       # |-0.5| between the lean (0.35) and strong (0.7) cut-offs
    one_story = P.sentiment(reads_body(lean=None, stories=1, neg=1, strong=False), cfg, symbol="INFY", index=False)
    assert one_story["reading"] is None and one_story["reason"].endswith("no clear lean, not counted")
    assert P.sentiment(reads_body(), cfg, symbol="TCS", index=False)["reason"] == "no Drishti story linked in the last 3 days"
    assert P.sentiment(None, cfg, symbol="INFY", index=False)["status"] == P.UNAVAILABLE


def test_an_index_reads_the_stories_of_its_own_members_together():
    part = P.sentiment(reads_body(), mood_cfg(), symbol="NIFTY", index=True)
    assert part["reading"] == -2 and part["facts"]["scope"] == "the index's own members"
    assert part["facts"]["names_with_news"] == 9 and part["facts"]["names_asked"] == 50
    assert "(the index's own members)" in part["reason"]


def test_a_counted_sentiment_part_moves_the_label_by_its_weight_only():
    cfg = mood_cfg()
    assert cfg["weights"]["sentiment"] == 0.5
    voting = P.sentiment(reads_body(), cfg, symbol="INFY", index=False)
    held_back = P.sentiment(reads_body(rec=record(negative="EARLY")), cfg, symbol="INFY", index=False)
    other = {"key": "price", "name": "Price today", "reading": 1, "status": P.OK, "facts": {}}
    with_vote = comp.compose([other, {"key": "breadth", "name": "Breadth", "reading": 1, "status": P.OK, "facts": {}}, voting], cfg)
    without = comp.compose([other, {"key": "breadth", "name": "Breadth", "reading": 1, "status": P.OK, "facts": {}}, held_back], cfg)
    assert without["score"] == 1.0 and with_vote["score"] == pytest.approx((1.0 + 1.0 - 2 * 0.5) / 2.5, abs=0.01)
    assert "News sentiment (provider)" in with_vote["against"] and "News sentiment (provider)" not in without["against"]

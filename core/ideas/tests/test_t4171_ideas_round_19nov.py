"""The Ideas round of the 19 Nov 2026 live check (T-4171 and the rows it names: T-3842, T-3917, T-4054), service side.

Seen live, in session, on Ideas:
* 'Not offered · VIJAYA' and 'Not offered · SONACOMS' (stock ideas) opened a card titled 'The alert' with nothing in
  it; the served row had no reason and no facts, although the notice's own stored payload says why;
* seven contracts were two rows in Info: 'Not offered · POLYCAB DEC 7200 PE' beside 'Buy POLYCAB DEC 7200 PE · Missed';
* an option setup's reason was cut mid-sentence and its card had no contract facts;
* 'Stop hit · PAYTM' (a result of an idea nobody holds) opened an empty card and did not say it is paper;
* a sent idea that could no longer be taken served its reason ('signal gone ...') and showed it nowhere.

Mocked monitor builds, fixed times; every test fails on the code before this round."""
from __future__ import annotations

from ideas import desk_view
from ideas.alerts import needs_you
from ideas.ideas import monitor_cards
from ideas.tests.test_t3266_desk_view import monitor_result
import pytest

@pytest.fixture(autouse=True)
def _holding_config(monkeypatch):
    """The mechanics of the holds, on the file as it was while they were on (the shipped one lifts them, owner 11 Dec 2026)."""
    from pathlib import Path
    monkeypatch.setenv("MIA_FAMILY_STANDING_CONFIG", str(Path(__file__).parent / "fixtures" / "family_standing_holds.yaml"))


def _body(alerts: list[dict], lanes: list[dict] | None = None, items: list[dict] | None = None) -> dict:
    queue = {"items": items or [], "blocked": [], "hard_to_exit": [], "held": [], "notices": [], "watch": [],
             "why_none": {"text": "", "lane_rows": lanes or []}}
    return desk_view.build(monitor_result(queue=queue, alerts=alerts, waiting=[], active=[]), {"version": "m"})


def _rows(alerts: list[dict], lanes: list[dict] | None = None) -> dict:
    return {r["key"]: r for r in _body(alerts, lanes)["rows"]}


def _inbox(event_type: str, symbol: str, category: str, title: str, **payload) -> dict:
    return {"event_id": f"e-{symbol}", "category": category, "status": "ALERT_ONLY", "title": title, "symbol": symbol,
            "event_at": "2026-11-19T09:15:00+05:30", "payload": {"event_type": event_type, "symbol": symbol, **payload}}


def _fact(row: dict, name: str):
    return next((f["value"] for f in row.get("facts") or [] if f["name"] == name), None)


def test_a_stock_not_offered_notice_carries_its_stored_reason_into_the_feed_and_the_card():
    item = _inbox("NOT_OFFERED", "VIJAYA", "STOCK_IDEA", "NOT OFFERED · VIJAYA", idea_id="I-VIJ", price=1012.5, kind="EQUITY",
                  side="BUY", detail={"reason": "missed_ended", "why": "Late by 22 min. The idea had already ended (closed)"})
    alert = monitor_cards._alert(item)
    assert alert["said"] == {"why": "Late by 22 min. The idea had already ended (closed)", "price": 1012.5}
    row = _rows([{**alert, "alert_id": "A1", "kind": "NOT_OFFERED", "severity": "info"}])["alert:A1"]
    assert row["label"] == "Not offered · VIJAYA"
    assert row["why"] == "Late by 22 min. The idea had already ended (closed)", "old code: None, an empty card"
    assert _fact(row, "What happened") == "Not offered" and _fact(row, "On") == "VIJAYA"
    assert _fact(row, "Price then") == "1,012.50"
    assert row["case"]["why"] == [row["why"]] and row["case"]["chart"] == {"symbol": "VIJAYA"}
    assert row["idea_kind"] == "stocks" and row["underlying"] == "VIJAYA"   # found under the Stocks button too


def test_any_other_row_of_the_feed_stays_as_small_as_it_was():
    item = _inbox("NEW_IDEA", "TVSMOTOR", "STOCK_IDEA", "NEW IDEA · TVSMOTOR", idea_id="I-TVS", price=4488.0)
    assert "said" not in monitor_cards._alert(item)


def _setup(ts: str, symbol: str, status: str, words: str) -> dict:
    return {"trigger_id": f"t-{ts}", "symbol": symbol, "tradingsymbol": ts, "side": "PE", "status": status,
            "words": words, "at": "2026-11-19T10:00:00+05:30", "idea_id": None, "rule": "Watchlist · staged breakdown"}


def test_a_contracts_not_offered_notice_is_its_setups_own_card_not_a_second_row():
    notice = {"alert_id": "N1", "kind": "NOT_OFFERED", "severity": "info", "category": "OPTION_IDEA",
              "name": "POLYCAB DEC 7200 PE", "tradingsymbol": "POLYCAB26DEC7200PE", "symbol": "POLYCAB",
              "title": "POLYCAB 7200 PE · 922 s · Missed: seen 15 min after the 10:00 candle",
              "fired_at": "2026-11-19T04:45:22+00:00"}
    other = {**notice, "alert_id": "N2", "name": "UPL DEC 565 CE", "tradingsymbol": "UPL26DEC565CE", "symbol": "UPL"}
    rows = _rows([notice, other], [_setup("POLYCAB26DEC7200PE", "POLYCAB", "Missed", "Missed: seen 15 min after the 10:00 candle")])
    about = [r["label"] for r in rows.values() if "POLYCAB" in r["label"]]
    assert about == ["Buy POLYCAB DEC 7200 PE"], "old code: also 'Not offered · POLYCAB DEC 7200 PE'"
    assert "alert:N2" in rows   # a notice with no setup card of its own keeps its row
    assert rows["alert:N2"]["idea_kind"] == "stock_options" and rows["alert:N2"]["side"] == "call"
    assert all("contract_key" not in r for r in rows.values())   # the merge key is never served


def test_an_option_setup_card_says_its_whole_reason_and_its_contract():
    words = ("Not alerted yet: could not read the quote for 2 min; tried again on a later close (its quote did not change "
             "since 10:15:54 (82 s, max 15 s): too thin a contract)")
    row = _rows([], [_setup("COROMANDEL26DEC1980CE", "COROMANDEL", "Not alerted", words)])["lane:t-COROMANDEL26DEC1980CE"]
    assert row["why"].endswith("too thin a contract)"), "old code: cut at 140 characters, mid-sentence"
    assert _fact(row, "Contract") == "COROMANDEL DEC 1980 CE" and _fact(row, "Underlying") == "COROMANDEL"
    assert _fact(row, "Signal candle closed") == "10:00" and _fact(row, "Outcome") == "Not alerted"


def test_a_result_of_an_idea_you_do_not_hold_says_it_is_paper_and_what_happened():
    hit = {"alert_id": "S1", "kind": "STOP_HIT", "severity": "info", "category": "STOCK_IDEA", "symbol": "PAYTM",
           "idea_id": "I-PAYTM", "title": "STOP HIT · PAYTM", "fired_at": "2026-11-19T04:40:00+00:00",
           "said": {"price": 1180.4}}
    row = _rows([hit])["alert:S1"]
    assert row["label"] == "Stop hit · PAYTM" and row["paper_result"] is True
    assert row["why"] == "Paper result: the idea's own tracking, not a trade of yours. Stop hit at 1,180.40."
    assert {"text": "Paper", "tone": "mute", "title": desk_view.PAPER_RESULT} in row["chips"]
    assert _fact(row, "Tracking") == "Paper, not your trade"
    mine = _rows([{**hit, "alert_id": "S2", "position_id": "P1", "category": "PERSONAL_TRADE"}])
    assert "alert:S2" not in mine   # a result on your own position is on Trades, never called paper
    for stamp in ({"held_link_id": "L1"}, {"held_contract": True}):   # an idea you entered, a contract you hold
        entered = _rows([{**hit, "alert_id": "S3", **stamp}])["alert:S3"]
        assert "paper_result" not in entered and "Paper" not in (entered["why"] or "") and not entered.get("chips")


def test_an_information_row_never_opens_empty():
    row = _rows([{"alert_id": "T1", "kind": "TRAILING_STOP_HIT", "severity": "info", "symbol": "NIFTY",
                  "tradingsymbol": "NIFTY26N1725300CE", "title": "Trailing stop hit · NIFTY26N1725300CE",
                  "fired_at": "2026-11-09T05:01:00+00:00"}])["alert:T1"]
    assert row["why"] == desk_view.ALERT_SAYS_NO_MORE and _fact(row, "What happened") == "Trailing stop hit"


def test_stored_lines_are_said_in_plain_words_on_the_card():
    """T-3812 reopened: 'Setup score 53.6 (weights UNCALIBRATED)' and 'PULLBACK is UNPROVEN (class s4 short term
    reversal)' on a sent idea. Old code: served as stored."""
    from ideas import desk_view_facts
    from ideas.desk_view_words import plain
    item = {"payload": {"kind": "EQUITY", "side": "BUY", "price": 4488.0},
            "idea_lines": ["Setup score 53.6 (weights UNCALIBRATED)"],
            "backtest_advisory": {"text": "Backtest: no past evidence (PULLBACK is UNPROVEN (class s4 short term reversal)) — "
                                          "advisory, not a block"}}
    lines = desk_view_facts.extras(item, "stock", False, "2026-11-19T04:30:00+00:00", plain)["lines"]
    assert "Setup score 53.6 (a first-estimate score, not yet checked against results)" in lines
    assert "Backtest: no past evidence (PULLBACK is not proven on paper yet) — advisory, not a block" in lines
    assert not [x for x in lines if "UNCALIBRATED" in x or "UNPROVEN" in x or "class s4" in x]


def test_the_market_regime_on_another_index_says_it_was_read_on_nifty():
    """T-3812 reopened: 'NIFTY downtrend' on a MIDCPNIFTY idea read as that index's own trend. Old code: the same words
    whatever the underlying."""
    from ideas import desk_view_facts
    from ideas.desk_view_words import plain

    def setting(symbol: str) -> dict:
        lane = {"audit": {"regime": {"state": "downtrend"}, "scenario": {"name": "Range", "label": ""}}}
        return desk_view_facts.setting({"payload": {"symbol": symbol, "kind": "OPTION", "option_lane": lane}}, plain)
    assert setting("MIDCPNIFTY")["regime"] == "Market regime, read on NIFTY: downtrend"
    assert setting("NIFTY")["regime"] == "NIFTY downtrend" and setting("HEROMOTOCO")["regime"] == "NIFTY downtrend"


def test_a_holding_review_fills_the_why_and_levels_cards_every_idea_has():
    """T-3812 reopened: four 'No ... recorded' cards beside a holding row. Old code: the review row had no case."""
    review = {"symbol": "SHIPWAVES", "state": "OK", "account": "A", "account_label": "Account A", "action_text": "Hold to target",
              "price": 250.0, "stop": {"price": 235.32}, "targets": [{"price": 262.0, "kind": "RESISTANCE"}],
              "reasons": ["Above its 200-day average", "No lower low in 20 sessions"], "session": "2026-11-18"}
    row = desk_view.review_row(review)
    assert row["case"]["why"] == ["Above its 200-day average", "No lower low in 20 sessions"]
    assert [(lv["name"], lv["value"]) for lv in row["case"]["levels"]] == [("Stop", "235.32"), ("Target", "262.00")]
    assert row["case"]["chart"] == {"symbol": "SHIPWAVES"}
    assert desk_view.review_row({"symbol": "X", "state": "NO_DATA", "reasons": ["no day bars stored for X"]})["case"]["levels"] == []


def test_a_hedge_row_names_its_contracts_never_their_raw_codes():
    """T-3812 reopened: 'NIFTY26DEC24100PE: no quote' on a hedge row. Old code: the raw trading code as stored."""
    row = desk_view.experimental_row({"producer": "hedges", "key": "hedges:A:index_put", "idea_kind": "strategies",
                                      "label": "NIFTY portfolio hedge", "status": "No live price",
                                      "lines": ["NIFTY26DEC24100PE: no quote"],
                                      "legs": ["Buy 1 lot NIFTY26DEC24100PE at 112.50"],
                                      "facts": [{"name": "Contracts", "value": "Buy NIFTY26DEC24100PE at 112.50"}]})
    assert row["lines"] == ["NIFTY DEC 24100 PE: no quote"]
    assert row["legs"] == ["Buy 1 lot NIFTY DEC 24100 PE at 112.50"]
    assert row["facts"] == [{"name": "Contracts", "value": "Buy NIFTY DEC 24100 PE at 112.50"}]
    assert desk_view.contract_words("Held in Account A: 12 lots, no code here") == "Held in Account A: 12 lots, no code here"


def test_an_index_levels_card_names_the_index_as_its_title_does():
    from ideas import desk_view_case
    why = desk_view_case.level_case("MIDCPNIFTY", 14375.0, 14210.5)["why"]
    assert why[0].startswith("A Midcap NIFTY close above 14,375.00")   # old: 'a MIDCPNIFTY candle'
    assert why[1].startswith("A Midcap NIFTY close below 14,210.50")


def test_a_sent_idea_that_can_no_longer_be_taken_says_why_on_its_face():
    from ideas.alerts import lifecycle
    from ideas.tests.test_t3266_desk_view import idea
    words = ("Was ready at 09:35. No longer takeable since 09:39: signal gone: NIFTY closed 25,150.20 at 09:39, back over "
             "the 25,141.80 it broke")
    gone = idea("nifty", "NIFTY", "09:35", action="WATCH",
                watch_reason="signal gone: NIFTY closed 25,150.20 at 09:39, back over the 25,141.80 it broke",
                lifecycle={"state": lifecycle.NO_LONGER_TAKEABLE, "words": words, "sent_at": "2026-11-09T09:36:00+05:30",
                           "since": "2026-11-09T09:39:20+05:30"})
    row = next(r for r in _body([], items=[gone])["rows"] if r["key"] == "idea:nifty")
    assert row["band"] == "act" and row["part"] == needs_you.RUNNING and row["status"] == "No longer takeable"
    assert row["lines"][0] == row["why"] and "signal gone: NIFTY closed 25,150.20 at 09:39" in row["lines"][0], \
        "old code: the reason was served as `why` only, which the list and a live idea's card do not draw"

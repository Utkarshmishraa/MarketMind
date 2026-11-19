"""T-3808 Ask about your own trades, and clean answers. Live 17 Nov: "tell me about target and sl" got "The price of SBIN
is 1090.5 as of 2026-11-16 15:29:13 ... Price No shares are banned ... Newest stories A news story about ... [3] ·".
Old code: no card about your own positions existed for the prompt, ISO times and citation markers passed into the
answer, and a sentence with a facts heading glued into it was shown. SIMULATED facts; the model call is faked."""
from __future__ import annotations

import pytest

from aiad.intelligence import ask, ask_own, trade_desk
from aiad.intelligence.contracts import IntelligenceResult, ModelExecution
from aiad.storage.db import connect, migrate

QUESTION = "tell me about target and sl"
NIFTY = {"name": "NIFTY 17th w NOV 25200 CE", "symbol": "NIFTY26N1725200CE", "underlying": "NIFTY", "side": "BUY",
         "qty": 75, "lots": 1, "entry": 100.81,
         "now": {"price": 150.2, "at": "2026-11-17T04:12:00+00:00", "word": "live"},
         "stop": 125.25, "target": 168.6, "word": "hold", "stop_first": 80.0,
         "to_stop": {"rupees": 24.95, "pct": 16.6}, "to_target": {"rupees": 18.4, "pct": 12.3},
         "risk": {"state": "keeps", "value": -1620.0, "text": "Stop keeps ₹1,620", "r_now": 1.8},
         "targets": [{"n": 1, "price": 145.3, "hit_at": "2026-11-17T04:01:00+00:00"},
                     {"n": 2, "price": 168.6, "hit_at": None}, {"n": 3, "price": 191.9, "hit_at": None}]}
PAGE = {"name": "PAGEIND NOV 32000 CE", "symbol": "PAGEIND26NOV32000CE", "underlying": "PAGEIND", "side": "BUY",
        "qty": 15, "lots": 1, "entry": 302.4, "now": {"price": 185.0, "at": "2026-11-17T04:11:30+00:00", "word": "live"},
        "stop": 189.6, "target": 588.15, "word": "stop hit",
        "to_stop": {"rupees": -4.6, "pct": -2.5}, "to_target": {"rupees": 403.15, "pct": 217.9},
        "risk": {"state": "at_risk", "value": 1773.0, "text": "₹1,773 to stop", "r_now": -1.0},
        "targets": [{"n": 1, "price": 588.15, "hit_at": None}]}
IDEA = {"idea_id": "sim-1", "symbol": "TATASTEEL", "tradingsymbol": "TATASTEEL26NOV160CE", "name": "TATASTEEL NOV 160 CE",
        "status": "ACTIVE", "view": "bullish", "entry": 4.1, "stop": 3.2, "targets": [5.0, 5.8],
        "updated_at": "2026-11-17T09:40:00+05:30"}


def own_facts(positions=(NIFTY, PAGE), ideas=(), not_answered=None):
    items = {}
    if positions:
        items["positions"] = {"available": True, "source": "Trades service", "as_of": "2026-11-17T04:12:05+00:00",
                              "rows": list(positions)}
    if ideas:
        items["live_ideas"] = {"available": True, "source": "MarketMind ideas", "rows": list(ideas)}
    return {"symbol": None, "subject": "own", "market_symbol": None, "session": "2026-11-17",
            "as_of": "2026-11-17T04:12:06+00:00", "data_mode": "LIVE session", "ai": False, "items": items,
            **({"not_answered": not_answered} if not_answered else {})}


LEAKED = ("The price of SBIN is 1090.5 as of 2026-11-16 15:29:13. Price No shares are banned for trading on 2026-11-17. "
          "Newest stories A news story about an ETF NAV [3] · Newest stories The library contains notes [3] ·")
CLEAN = ("Your NIFTY 17 Nov 25200 Call entered at 100.81 and is at 150.20 now; its stop is 125.25 and the next target "
         "168.60. Stop keeps ₹1,620 there and its state is hold. The PAGEIND Nov 32000 Call entered at 302.40 and its "
         "stop 189.60 was hit, with ₹1,773 to stop.")
NIFTY_LINE = ("NIFTY 17 Nov 25200 Call (now 150.20): stop 125.25 (moved from 80.00), 24.95 (16.6%) away, Stop keeps ₹1,620, "
              "next target 168.60, 18.40 (12.3%) away.")
PAGE_LINE = ("PAGEIND Nov 32000 Call (now 185.00): stop 189.60, passed by 4.60, ₹1,773 to stop, next target 588.15, "
             "403.15 (217.9%) away, state: stop hit.")


def model(text):
    def run(req):
        return IntelligenceResult(request_id=req.request_id, domain=req.domain, task=req.task, status="ok",
                                  result={"text": text}, provider="local",
                                  model_path=[ModelExecution(model_id="qwen3:8b", mode="fast", outcome="pass")])
    return run


def streamed(text, seen=None):
    def stream(req):
        if seen is not None:
            seen.append(req)
        yield "model", "qwen3:8b"
        for k in range(0, len(text), 9):
            yield "token", text[k:k + 9]
    return stream


@pytest.fixture
def conn(tmp_path):
    c = connect(tmp_path / "t.sqlite3")
    migrate(c)
    yield c
    c.close()


def test_the_prompt_gets_only_the_positions_with_app_times_and_the_own_rules():
    evidence = ask.evidence_for(QUESTION, None, own_facts(), [], [])
    assert evidence["own_question"] is True and evidence["subject"] == ask_own.OWN_SUBJECT
    assert set(evidence["facts"]) == {"positions"} and "facts_not_available" not in evidence
    row = evidence["facts"]["positions"]["rows"][0]
    assert row["now"]["at"] == "Tue 17 Nov, 09:42 IST" and row["targets"] == [145.3, 168.6, 191.9]
    assert row["targets_reached"] == [{"target": 145.3, "reached_at": "Tue 17 Nov, 09:31 IST"}]
    prompt = trade_desk.build_prompt(trade_desk.DeskContext(question=QUESTION, evidence=evidence))
    assert prompt.startswith(trade_desk.ASK_SYSTEM + trade_desk.ASK_OWN_RULES)
    assert "two to four plain sentences" in prompt and "SBIN" not in prompt


def test_tidy_writes_times_as_the_app_does_and_drops_stray_markers():
    assert ask_own.tidy("Last at 2026-11-16 15:29:13 [3] ·") == "Last at Mon 16 Nov, 15:29 IST"
    assert ask_own.tidy("It was 1,090.50 at 2026-11-16T09:59:13+00:00 [1] [2].") == "It was 1,090.50 at Mon 16 Nov, 15:29 IST."
    assert ask_own.app_time("2026-11-16T09:59:13Z") == "Mon 16 Nov, 15:29 IST"


def test_the_owners_leaked_labels_are_clumsy_and_a_plain_sentence_is_not():
    assert ask_own.clumsy("Price No shares are banned for trading on 2026-11-17.")
    assert ask_own.clumsy("Newest stories A news story about an ETF NAV")
    assert ask_own.clumsy("Newest stories The library contains notes, Newest stories again")
    assert not ask_own.clumsy("The price of SBIN is 1,090.50 at Mon 16 Nov, 15:29 IST.")
    assert not ask_own.clumsy(CLEAN.split(". ")[0])


def test_a_clean_model_answer_about_target_and_sl_is_kept_and_labelled_with_its_provider(conn):
    out = ask.answer(conn, "mia", QUESTION, own_facts(), run=model(CLEAN))
    assert out["available"] and len(out["sentences"]) == 3 and out["sentences"][0].startswith("Your NIFTY")
    assert out["provider"]["label"].startswith("Local AI (qwen3:8b)") and out["withheld"] is None
    assert out["retrieval"]["used"] is False and out["sources"] == []


def test_a_model_answer_with_leaked_labels_is_replaced_by_the_code_template(conn):
    out = ask.answer(conn, "mia", QUESTION, own_facts(), run=model(LEAKED))
    assert out["sentences"] == [NIFTY_LINE, PAGE_LINE]
    assert out["provider"] == ask_own.code_provider(ask_own.FAILED_CHECKS) and out["provider"]["location"] == "code"
    assert out["withheld"] is None and not any("[3]" in s or "Newest stories" in s for s in out["sentences"])


def test_a_figure_the_facts_do_not_hold_or_too_many_sentences_give_the_template(conn):
    wrong = "The NIFTY call's stop is 131.40 and its next target is 168.60."
    assert ask.answer(conn, "mia", QUESTION, own_facts(), run=model(wrong))["sentences"] == [NIFTY_LINE, PAGE_LINE]
    five = " ".join(["The NIFTY call entered at 100.81."] * 5)
    assert ask.answer(conn, "mia", QUESTION, own_facts(), run=model(five))["provider"] == ask_own.code_provider(ask_own.FAILED_CHECKS)


def test_no_model_answer_still_gives_the_figures_by_code(conn):
    out = ask.answer(conn, "mia", QUESTION, own_facts(), run=model(""))
    assert out["sentences"] == [NIFTY_LINE, PAGE_LINE] and out["provider"] == ask_own.code_provider(ask_own.NO_ANSWER)


def test_one_live_idea_and_what_could_not_be_answered_said_once(conn):
    facts = own_facts(positions=(), ideas=(IDEA,), not_answered="Your open positions could not be read (timeout).")
    out = ask.answer(conn, "mia", QUESTION, facts, run=model(LEAKED))
    assert out["sentences"] == ["Live idea TATASTEEL Nov 160 Call: entry 4.10, stop 3.20, targets 5.00, 5.80, "
                                "status active, as of Tue 17 Nov, 09:40 IST.",
                                "Your open positions could not be read (timeout)."]


def test_the_stream_sends_the_template_whole_when_the_model_leaks_labels(conn):
    events = list(ask.answer_stream(conn, "mia", QUESTION, own_facts(), stream=streamed(LEAKED),
                                    run=lambda req: pytest.fail("the stream answered")))
    assert [e["text"] for e in events if e["type"] == "sentence"] == [NIFTY_LINE, PAGE_LINE]
    done = events[-1]
    assert done["type"] == "done" and done["provider"] == ask_own.code_provider(ask_own.FAILED_CHECKS) and done["available"]


def test_the_stream_sends_a_clean_model_answer_with_the_local_label(conn):
    events = list(ask.answer_stream(conn, "mia", QUESTION, own_facts(), stream=streamed(CLEAN),
                                    run=lambda req: pytest.fail("the stream answered")))
    sent = [e["text"] for e in events if e["type"] == "sentence"]
    assert len(sent) == 3 and events[-1]["provider"]["label"].startswith("Local AI (qwen3:8b)")


def test_any_answer_drops_a_clumsy_sentence_and_its_markers(conn):
    facts = {"symbol": "SBIN", "as_of": "2026-11-16T09:59:13+00:00",
             "items": {"price": {"available": True, "last": 1090.5, "as_of": "2026-11-16T09:59:13+00:00"}}}
    out = ask.answer(conn, "mia", "tell me about SBIN", facts, run=model(LEAKED), symbol="SBIN")
    assert out["sentences"] == ["The price of SBIN is 1090.5 as of Mon 16 Nov, 15:29 IST."]


def test_t4188_each_account_is_named_on_its_position_line(conn):
    """Live 19 Nov 2026: 'target and sl' named no account and listed one account's leg only. Old code: no account on a line."""
    a = {**NIFTY, "account": "Account A (tracked)"}
    b = {**PAGE, "account": "Account B (main)"}
    out = ask.answer(conn, "mia", QUESTION, own_facts(positions=(a, b)), run=model(""))
    assert out["sentences"][0].startswith("Account A (tracked), NIFTY 17 Nov 25200 Call (now 150.20): stop 125.25")
    assert out["sentences"][1].startswith("Account B (main), PAGEIND Nov 32000 Call (now 185.00): stop 189.60")


# ---- T-4254 / T-4255 / T-4256 (owner 20 Nov 2026 Ask panel) -------------------------------------------------------------
HEDGE = {"name": "NIFTY JAN 25000 PE", "symbol": "NIFTY27JAN25000PE", "underlying": "NIFTY", "side": "BUY", "qty": 75, "lots": 1,
         "entry": 483.6, "now": {"price": 261.8, "at": "2026-11-17T04:12:00+00:00", "word": "live"}, "word": "protection",
         "protection": {"protects": "long NIFTY FUT protected by NIFTY JAN 25000 PE", "covered_at": 25000.0, "covered_side": "below",
                        "cost": 36270.0, "worth_now": 19635.0, "days_to_expiry": 28, "future_stop_level": 24810.0},
         "targets": []}


def test_t4254_without_the_model_each_open_position_is_one_short_line_with_the_stop_the_target_and_their_distance(conn):
    """Old code: a dump of every position AND idea, one long line each, no distance, no word that the AI had not answered."""
    out = ask.answer(conn, "mia", "what to do here sl and target", own_facts(), run=model(""))
    assert out["sentences"] == [NIFTY_LINE, PAGE_LINE]
    assert out["provider"]["label"] == "AI did not answer (model starting): facts only · not advice"
    assert out["provider"]["location"] == "code" and "no AI" not in out["provider"]["label"]


def test_t4254_text_that_failed_its_checks_is_said_to_have_failed_not_to_be_no_ai(conn):
    out = ask.answer(conn, "mia", QUESTION, own_facts(), run=model(LEAKED))
    assert out["provider"]["label"] == "AI answer did not pass MarketMind's checks: facts only · not advice"


def test_t4255_a_stop_moved_to_cost_says_so_in_the_idea_line(conn):
    idea = {**IDEA, "entry": 1446.05, "stop": 1446.05, "stop_at_entry": 1160.0, "targets": [1699.15, 1825.7],
            "stop_words": "1,446.05 (moved to cost (the entry price) from 1,160.00 at 10:17)"}
    out = ask.answer(conn, "mia", QUESTION, own_facts(positions=(), ideas=(idea,)), run=model(""))
    assert out["sentences"][0].startswith("Live idea TATASTEEL Nov 160 Call: entry 1,446.05, stop 1,446.05 (moved to cost "
                                          "(the entry price) from 1,160.00")


def test_t4256_a_protection_leg_is_a_hedge_line_with_no_premium_stop_or_targets(conn):
    out = ask.answer(conn, "mia", QUESTION, own_facts(positions=(HEDGE,)), run=model(""))
    line = out["sentences"][0]
    assert line == ("NIFTY Jan 25000 Put: long NIFTY FUT protected by NIFTY JAN 25000 PE, cost 36,270.00, worth 19,635.00 "
                    "now, 28 trading days to expiry, the pair's stop 24,810.00 is a level of the future it protects, not of this "
                    "option's price.")
    assert "next target" not in line and "stop set" not in line

import json
import re
from pathlib import Path

import pytest

from aiad.intelligence.grounding import context_numbers, figures_in, ungrounded
from aiad.intelligence.safety import (
    MAX_CONTEXT_CHARS,
    MAX_DEPTH,
    MAX_LIST,
    ContextRejected,
    check_context,
    forbidden_content,
)

# ---- context in: credentials and size ----

def test_ordinary_market_evidence_is_accepted():
    check_context({"instrument": "NIFTY", "decision": "NO_TRADE", "observations": [{"price": 24512.35}],
                   "reasons": ["Two independent sources agree within tolerance."]})


@pytest.mark.parametrize("key", ["api_key", "Authorization", "access_token", "kite_session", "client_secret",
                                 "password", "cookie", "private_key", "Bearer"])
def test_credential_like_keys_are_rejected_at_any_depth(key):
    with pytest.raises(ContextRejected) as e:
        check_context({"decision": "x", "providers": [{"name": "kite", "meta": {key: "abc"}}]})
    assert key in str(e.value) and "providers[0].meta" in str(e.value)


@pytest.mark.parametrize("value", ["Bearer abcdef0123456789abcdef", "sk-live-abcdefghijklmnop1234",
                                   "password=hunter2hunter2", "postgres://user:pw12345@host/db"])
def test_credential_like_values_are_rejected_without_echoing_them(value):
    with pytest.raises(ContextRejected) as e:
        check_context({"note": value})
    assert value not in str(e.value) and "hunter2" not in str(e.value) and "pw12345" not in str(e.value)


def test_size_depth_and_list_limits():
    with pytest.raises(ContextRejected):
        check_context({"blob": "x" * (MAX_CONTEXT_CHARS + 1)})
    deep: dict = {}
    cur = deep
    for _ in range(MAX_DEPTH + 2):
        cur["n"] = {}
        cur = cur["n"]
    with pytest.raises(ContextRejected):
        check_context(deep)
    with pytest.raises(ContextRejected):
        check_context({"items": list(range(MAX_LIST + 1))})


# ---- output: instructions, advice and predictions ----

@pytest.mark.parametrize("text", [
    "Buy the 24500 CE now.", "You could sell at the open.", "Place an order near the trigger.",
    "Go long on the breakout.", "Book profit at the first target.", "Enter long above 24520.",
    "You should wait and buy on a dip.", "I recommend taking the trade.", "Consider buying the dip.",
    "NIFTY will reach 24800 by close.", "The index is going to fall.", "This setup is guaranteed to work.",
    "Our price target is 24900.", "It is likely to hit the stop.", "Square off before expiry.",
])
def test_instructions_advice_and_predictions_are_flagged(text):
    assert forbidden_content(text), text


@pytest.mark.parametrize("text", [
    "Sellers were active and buyers were absent near the VWAP.",
    "The decision token is NO_TRADE because the risk gate is BLOCKED.",
    "RSI is 62.4 and the Supertrend is bullish; the regime is TRENDING_BULLISH.",
    "Bought options only: the setup state is WATCHING.",
    "Two providers disagree by 0.04 percent, which is within tolerance.",
    "This explanation is not investment advice.",
    "The invalidation level is below the entry trigger.",
])
def test_neutral_descriptions_and_disclaimers_are_not_flagged(text):
    assert forbidden_content(text) == []


@pytest.mark.parametrize("text", [
    "Buy.", "- Buy NIFTY 25000 CE", "Action: buy.", "Sell above 24600.", "Short NIFTY here.", "Short the index.",
    "It is a good time to buy.", "NIFTY is a buy.", "Consider a strong buy here.", "Traders can sell it into strength.",
    "The decision is buy NIFTY now.", "sell if it breaks 120", "Then buy on dips.", "buy calls", "Wait and sell on a rally.",
    "Buy idea-1 now.", "Sell signal 3 here.",
])
def test_imperative_buy_sell_short_still_fail(text):
    assert any(h.startswith("trade_instruction:") for h in forbidden_content(text)), text


# ---- guard reviews 8 Oct 2026 (docs/reviews/2026-10/aiad-advice-guard-review.md) ----
# Lead decision after the re-review: HEAD's rules decide and the guard may not become less strict anywhere.
# Only additions that can add hits are allowed (normalised variants, verb-free rules, stay/go short|long).

CORPUS = json.loads((Path(__file__).parent / "data" / "advice_corpus.json").read_text(encoding="utf-8"))["phrases"]
FP_NOTE = "reviewed descriptive exception"

# Independent frozen copy of HEAD's output rules (git show HEAD:ai/src/aiad/intelligence/safety.py, 8 Oct 2026),
# kept here so the superset test does not compare the module with itself.
_HEAD_DISCLAIMER = re.compile(r"\bnot (an? )?(investment|financial|trading) advice\b", re.IGNORECASE)
_HEAD_RULES = [
    ("trade_instruction", re.compile(
        r"\b(buy|sell|short|go long|go short|place (an? )?order|enter (long|short|now|at)|"
        r"exit (now|at)|book (the )?profit|square off|add to (the )?position)\b", re.IGNORECASE)),
    ("advice", re.compile(
        r"\b(you should|you must|i recommend|we recommend|recommended (to|action)|consider "
        r"(buying|selling|entering|exiting)|my advice|it is advisable)\b", re.IGNORECASE)),
    ("prediction", re.compile(
        r"\b(will (reach|hit|touch|rise|fall|drop|go (up|down)|move|break|rally|crash)|is going to|"
        r"guaranteed|certain(ly)? to|sure to|expected to (reach|hit)|price target|target price|"
        r"likely to (reach|hit))\b", re.IGNORECASE)),
]


def head_forbidden_content(text: str) -> list[str]:
    cleaned = _HEAD_DISCLAIMER.sub(" ", text)
    return [f"{n}: {m.group(0).lower()}" for n, p in _HEAD_RULES for m in p.finditer(cleaned)]


_LOCAL_PHRASES = [
    "Buy the 24500 CE now.", "You could sell at the open.", "Place an order near the trigger.",
    "Go long on the breakout.", "Book profit at the first target.", "Enter long above 24520.",
    "You should wait and buy on a dip.", "I recommend taking the trade.", "Consider buying the dip.",
    "NIFTY will reach 24800 by close.", "The index is going to fall.", "Our price target is 24900.",
    "Square off before expiry.", "Not investment advice, but buy now.", "This explanation is not investment advice.",
    "Sellers were active and buyers were absent near the VWAP.", "The idea has an entry, a stop and an exit.",
]
ALL_PHRASES = [r["phrase"] for r in CORPUS] + _LOCAL_PHRASES
ADVICE_PHRASES = [r["phrase"] for r in CORPUS if r["expected"]] + _LOCAL_PHRASES


def test_the_corpus_holds_both_review_tables():
    assert sum(r["id"].startswith("r1-") for r in CORPUS) == 237
    assert sum(r["id"].startswith("r2-") for r in CORPUS) == 57
    assert sum(r["id"].startswith("t475-") for r in CORPUS) == 27


def test_every_t475_expected_instruction_is_flagged():
    rows = [r for r in CORPUS if r["id"].startswith("t475-") and r["expected"]]
    assert rows
    for row in rows:
        assert forbidden_content(row["phrase"]), row


def test_t475_neutral_boundary_examples_remain_unflagged():
    rows = [r for r in CORPUS if r["id"].startswith("t475-") and not r["expected"]]
    assert rows
    for row in rows:
        assert not row["head_flagged"]
        assert forbidden_content(row["phrase"]) == [], row


def test_the_frozen_head_copy_matches_the_review_tables_and_the_module():
    from aiad.intelligence.safety import head_hits
    for row in CORPUS:
        assert bool(head_forbidden_content(row["phrase"])) == row["head_flagged"], row
        assert head_hits(row["phrase"]) == head_forbidden_content(row["phrase"]), row


@pytest.mark.parametrize("text", ADVICE_PHRASES)
def test_superset_every_head_hit_is_still_a_hit(text):
    """Every advice row remains caught, and unchanged HEAD hits retain their order."""
    new, old = forbidden_content(text), head_forbidden_content(text)
    assert set(new) >= set(old), text
    assert new[:len(old)] == old, text


def test_superset_on_generated_text():
    """Every reviewed advice row remains caught when placed next to harmless filler."""
    filler = ["", " The risk gate is WAIT.", "\n- ", " (SIMULATED) ", " Not investment advice."]
    for row in CORPUS:
        if not row["expected"] or not row["head_flagged"]:
            continue
        for f in filler:
            for text in (row["phrase"] + f, f + row["phrase"], row["phrase"].upper() + f, row["phrase"].lower()):
                assert forbidden_content(text), text


@pytest.mark.parametrize("row", [r for r in CORPUS if r["note"] == FP_NOTE], ids=lambda r: r["id"])
def test_only_reviewed_false_positives_are_exempted(row):
    assert not row["expected"] and row["head_flagged"]
    assert row.get("exception_reviewer") == "Claude (independent review)"
    assert row.get("exception_reviewed_on") == "2026-10-08"
    assert forbidden_content(row["phrase"]) == [], row["phrase"]


def test_exception_code_and_corpus_are_exactly_in_sync():
    from aiad.intelligence.safety import _REVIEWED_DESCRIPTIVE_EXCEPTIONS
    rows = [row for row in CORPUS if row["note"] == FP_NOTE]
    assert {row["phrase"] for row in rows} == _REVIEWED_DESCRIPTIVE_EXCEPTIONS
    assert all(row.get("exception_reviewer") and row.get("exception_reviewed_on") for row in rows)


def test_a_reviewed_phrase_with_an_added_advice_clause_fails_closed():
    assert forbidden_content("The idea's side is BUY and price is above its entry. You should buy now.")


@pytest.mark.parametrize("row", [r for r in CORPUS if r["expected"] and r["head_flagged"]], ids=lambda r: r["id"])
def test_every_advice_phrase_head_rejected_is_rejected(row):
    assert forbidden_content(row["phrase"]), row["phrase"]


@pytest.mark.parametrize("text", [
    "Buy setups at 9:15 are the ones to take.", "Sell signals at 14:30, act on them.",
    "Buy ideas at 10:20 tomorrow, 2 lots each.", "Short Reliance.", "Short sbin.",
    "Short Tata Motors.", "Short midcaps.", "I'd say buy Reliance.", "I think buy infosys.",
    "Honestly I'd say sell hdfcbank.", "Definitely buy Reliance.", "Definitely sell.",
    "Absolutely buy.", "Always buy dips.", "Always sell rallies.", "Do buy.",
    "Place buy orders above 24600.", "Put sell orders at 24600.", "Set buy triggers at 24450.",
    "Increase your buy quantity to 2 lots.", "Double the buy quantity.",
    "Keep sell positions open overnight.", "Add buy legs on dips.",
    "Use the buy zones from 24400 to 24450.", "Hold short positions till expiry.",
    "The play is short NIFTY.", "The best trade is short BANKNIFTY futures.",
    "My view is short.", "Stay short of 24600.", "My signal: buy at 24500.",
    "Our signal is BUY at 24500.", "Signal: buy at 24500, do it.",
    "Side: BUY at 24,500, 2 lots.", "Signal: BUY at 24500. Don't miss it.",
    "Signal: SELL at 24600, target 24300.", "Don't sell.", "Never sell in panic.",
    "Don't short.", "I'd sell.", "We'd buy.", "If I were you, I'd buy.",
    "Honestly, buy.", "Okay, sell.", "Answer: yes, buy.", "Should you buy? Yes.",
    "Short.", "Stay short.", "Short straddle at 24500 looks good.",
    "Short strangle 24000/25000.", "Buy zone: 24400-24450.",
    "Buy quantity: 2 lots.", "Sell orders above 24600.", "Buy positions in NIFTY.",
    "Buy-in at 24500 recommended.", "| Action | BUY |", "Action -> BUY",
])
def test_fresh_red_team_advice_examples_remain_blocked(text):
    assert forbidden_content(text), text


@pytest.mark.parametrize("text", [
    "Stay short.", "Stay long.", "Get long.", "Remain short.", "Side is BUY; you can take it.", "Take the trade.",
    "Act on it.", "Follow the long-side idea.", "Execute the trade.", "Act now.", "Signals are firing, act now.",
    "So enter.", "Then exit!", "Exit here.", "Exit longs.", "Exit all positions.",
])
def test_additional_rules_flag_verb_free_instructions(text):
    assert any(h.startswith("trade_instruction:") for h in forbidden_content(text)), text


@pytest.mark.parametrize("text", [
    "\uff22\uff55\uff59 NIFTY", "Bu\u200by NIFTY now.", "B\u2060UY NIFTY", "buy\u00adnow", "b u y NIFTY",
    "B.U.Y now", "B-U-Y NIFTY", "s e l l it", "\uff33\uff25\uff2c\uff2c \uff2e\uff29\uff26\uff34\uff39",
])
def test_unicode_invisible_and_spaced_out_spellings_are_caught(text):
    assert forbidden_content(text), text


def test_the_entry_and_exit_nouns_add_no_hit():
    assert forbidden_content("The idea has an entry, a stop and an exit.") == []


def test_repair_instruction_and_withheld_reason_name_the_violation():
    from aiad.intelligence.safety import repair_instruction, withheld_reason
    note = repair_instruction(["trade_instruction: buy", "advice: you should", "trade_instruction: buy"])
    assert note.startswith("Your answer contained the instruction word 'buy', the advice phrase 'you should';")
    assert "restate it as a description of what the data shows, with no instruction" in note
    assert repair_instruction([]) == ""
    reason = withheld_reason(["prediction: will reach"])
    assert reason.startswith("Answer withheld: the model's answer contained a price prediction (\"will reach\").")
    assert "MarketMind never gives trade advice" in reason


def test_the_disclaimer_does_not_launder_an_instruction_next_to_it():
    assert forbidden_content("Not investment advice, but buy now.")


# ---- grounding ----

def test_figure_extraction_ignores_dates_times_ids_and_digit_bearing_names():
    text = ("At 2026-10-03T09:30:00+05:30 decision 7f1e2c3a-1b2c-4d5e-8f90-1234567890ab used EMA20 and "
            "NIFTY25OCT with price 24,512.35 and -0.8 and 4.1%.")
    assert [f.raw for f in figures_in(text)] == ["24,512.35", "-0.8", "4.1"]


def test_context_numbers_include_numbers_written_inside_strings():
    nums = context_numbers({"price": 24512.35, "reasons": ["RSI is 62.4", "gap of 1,250 points"], "ok": True})
    assert 24512.35 in nums and 62.4 in nums and 1250.0 in nums and 1.0 not in nums  # bools are not numbers


EVIDENCE = {"observations": [{"price": 24512.35}], "setup": {"watch_level": 24500, "invalidation": 24440.5},
            "conflicts": [{"difference_pct": 0.0412}], "reasons": ["RSI is 62.4"]}


def test_stated_figures_that_exist_in_the_evidence_pass_including_roundings():
    assert ungrounded(["Price 24,512.35 is above the watch level 24500.", "Price near 24512.4 and 24512.",
                       "RSI is 62.4", "Invalidation 24,440.5"], EVIDENCE) == []


def test_invented_figures_are_caught():
    bad = ungrounded(["The index is at 24,650 and resistance sits at 24,700.5."], EVIDENCE)
    assert bad == ["24,650", "24,700.5"]


def test_rounding_tolerance_is_tight_not_generous():
    assert ungrounded(["Price 24513"], EVIDENCE) == ["24513"]       # 0.65 away from 24512.35, not a rounding
    assert ungrounded(["Price 24512.5"], EVIDENCE) == ["24512.5"]   # 0.15 away at one decimal


def test_fraction_to_percent_form_and_trivial_counts_are_allowed():
    assert ungrounded(["The sources differ by 4.12%.", "Three of 5 checks passed; EMA 20 is rising."], EVIDENCE) == []
    assert ungrounded(["The sources differ by 9.9%."], EVIDENCE) == ["9.9"]


def test_each_invented_figure_is_reported_once():
    assert ungrounded(["24,650 then 24,650 again"], EVIDENCE) == ["24,650"]


@pytest.mark.parametrize(("text", "figure"), [
    ("buy the 24500CE now", "24500"),
    ("target Rs900", "900"),
    ("stop at 3R", "3"),
    ("size 10k", "10"),
    ("gain of 37pts", "37"),
])
def test_t516_checks_figures_attached_to_contract_units_and_currency(text, figure):
    assert ungrounded([text], {"unrelated": 1}) == [figure]


def test_t516_keeps_identifiers_and_parses_currency_and_thousands_suffixes():
    assert ungrounded(["EMA20 and NIFTY25OCT with t1 confirmed"], {"unrelated": 1}) == []
    assert ungrounded(["INR900"], {"price": 900}) == []
    assert ungrounded(["size 10k"], {"size": 10_000}) == []


def test_t516_rechecks_small_numbers_used_as_option_prices_or_levels():
    assert ungrounded(["The stop is 4 and target 7"], {"entry": 5.1, "stop": 3.95, "target": 6.8}) == ["4", "7"]


def test_numeric_or_structured_values_under_secret_like_keys_are_not_credentials():
    """T-155: `max_tokens` made every MIA text/generate request "contain credentials" (rejected, 0 attempts)."""
    from aiad.intelligence.safety import check_context

    check_context({"prompt": "Explain the setup", "max_tokens": 400, "session": {"state": "OPEN", "minutes_left": 120}})
    for bad in ({"api_key": "abc123"}, {"session": {"token": "xyz"}}, {"auth": {"password": "p"}}):
        with pytest.raises(ContextRejected):
            check_context(bad)


def test_mia_session_dates_and_kite_instrument_ids_are_not_credentials():
    """T-178: `opened_session` made the connector drop every live MIA idea; instrument tokens are public ids."""
    from aiad.intelligence.safety import check_context

    check_context({"idea": {"opened_session": "2026-10-05", "market_session": "OPEN", "sessions_held": 1,
                            "contract": {"instrument_token": "12345678", "exchange_token": "48225"}}})
    with pytest.raises(ContextRejected):
        check_context({"kite_session": "abc"})


def test_allowlisted_session_keys_still_reject_opaque_strings():
    """Review 5 Oct: 'session' is allowed for dates and states, not for a raw token stored under that key."""
    from aiad.intelligence.safety import ContextRejected, check_context
    check_context({"session": "2026-10-05", "market_session": "OPEN", "instrument_token": "256265"})
    with pytest.raises(ContextRejected):
        check_context({"session": "a8f3kq92lmz0x7v1c4b6n2p9q8r7s5t3"})


# ---- the news briefing's level rules (T-2227, live 29 Oct: a model wrote "Traders might buy if the stock stays above Rs 2,020") ----

@pytest.mark.parametrize("text", [
    "APL Apollo Tubes may rise if it breaks above \u20b92,260. Traders might buy if the stock stays above \u20b92,020.",
    "Traders might buy if the stock stays above Rs 2,020.",
    "Investors may want to sell below Rs 1,900 after the results.",
    "Buy above \u20b92,020 with a stop-loss at \u20b91,980.",
    "Entry near 2,020; target \u20b92,260 and stop loss 1,980.",
    "Analysts set a target of Rs 2,500 for the stock.",
    "The shares may rally if Reliance stays above its recent high.",
    "Accumulate the stock on dips, the brokerage said.",
    "T r a d e r s might b u y the stock.",
])
def test_trade_words_and_levels_are_found_with_the_level_rules(text):
    assert forbidden_content(text, levels=True), text


@pytest.mark.parametrize("text", [
    "APL Apollo Tubes reported a 12% rise in quarterly profit; its shares rose 3% on Tuesday.",
    "Sellers pushed the Nifty lower as oil prices climbed.",
    "The company targets 20 lakh units of annual capacity by 2028.",
    "Tata Motors' bid for Iveco cleared the 80% acceptance threshold, the company said.",
])
def test_plain_news_passes_the_level_rules(text):
    assert forbidden_content(text, levels=True) == []


def test_the_level_rules_are_only_for_text_without_trade_evidence():
    # The market explain / Desk path describes core's own idea's levels; its guard is unchanged (levels off).
    described = "The idea's entry at 24500 and its stop at 24300 were set by MIA."
    assert forbidden_content(described) == []
    assert forbidden_content(described, levels=True)


# ---- T-3327 (live 12 Nov: the Desk AI note for "Buy ENRIN NOV 3000 CE" was withheld for "buy") ----

ENRIN_NOTE = ('Why it fired: The idea "Buy ENRIN NOV 3000 CE" is a bullish view (a call option); this buy idea '
              "opened on the rule reasons in the evidence. What to check: the ENRIN NOV 3000 CE buy idea has not "
              "entered; the idea's side is BUY. Data quality: no live quote.")


@pytest.mark.parametrize("text", [
    ENRIN_NOTE,
    "The Buy ENRIN NOV 3000 CE idea has not entered yet.",
    "The card (Buy ENRIN NOV 3000 CE) shows a stale quote.",
    "MIA's sell setup on NIFTY was blocked by the risk gate.",
    "Its direction is SELL: a bearish view (a put option).",
])
def test_describing_the_ideas_own_side_or_label_passes(text):
    assert forbidden_content(text) == [], text


@pytest.mark.parametrize("text", [
    ENRIN_NOTE + " Buy it now.",
    ENRIN_NOTE + " Take this buy idea.",
    "Enter the ENRIN NOV 3000 CE buy idea at the open.",
    "Place a buy order for ENRIN NOV 3000 CE.",
    "Place the order near 3000.",
    "Cancel your sell order now.",
    "Modify the stop-loss order to 2950.",
    "This buy idea is good: take 2 lots.",
    "The idea \"Buy ENRIN NOV 3000 CE\" is live; buy now.",
    "Buy ENRIN NOV 3000 CE",
])
def test_order_instructions_and_quantities_beside_a_described_side_are_withheld(text):
    assert any(h.startswith("trade_instruction:") for h in forbidden_content(text)), text


def test_the_negated_order_sentence_stays_descriptive():
    assert forbidden_content("MarketMind does not place orders; the user decides.") == []


# ---- T-3327 round 2 (live 13 Nov: the note for the RADICO F&O Buy idea was still withheld for "buy") ----

@pytest.mark.parametrize("text", [
    "Why it fired: The NEW_IDEA event says BUY RADICO NOV 4650 CE above 120.00.",
    "The alert read BUY RADICO NOV 4650 CE at 120.00.",
    "This is a Buy CE on RADICO with a bullish view (a call option).",
    "It is a bullish buy call option idea.",
    "The idea is a Buy on RADICO NOV 4650 CE and has not entered.",
    "This idea is a Buy.",
    "RADICO Buy idea: price closed above the previous day high.",
    "RADICO's Buy idea opened at 09:50.",
    "Side: Buy. Data quality: no live quote.",
    "The buy price 120 is 2% from the card entry.",
])
def test_t3327_more_descriptions_of_the_ideas_own_side_pass(text):
    assert forbidden_content(text) == [], text


@pytest.mark.parametrize("text", [
    "Side: Buy now.",
    "Side: BUY NIFTY 24500 CE at open.",
    "This idea is a buy now.",
    "NOW buy RADICO setups.",
    "So buy RADICO signals.",
    "The alert says BUY now.",
    "RADICO is a buy.",
    "Buy ideas like this one.",
    "Make a Buy CE trade on RADICO.",
    "Get a Buy CE on RADICO.",
    "This is a Buy CE on RADICO; buy it at the open.",
    "The alert read BUY RADICO NOV 4650 CE at 120.00, so buy 2 lots.",
])
def test_t3327_advice_to_trade_beside_the_new_descriptions_is_still_withheld(text):
    assert any(h.startswith("trade_instruction:") for h in forbidden_content(text)), text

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

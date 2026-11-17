"""T-4006 (owner 17 Nov 2026 12:00: "no alerts on Fin NIFTY and other index entire day"): 9 index signals on BANKEX,
FINNIFTY (the DEC contract) and NIFTY Next 50 ended "Not alerted yet: could not read the quote for 2 min".

Root cause (logs 17 Nov): the reads were answered. Kite's quote for these thin contracts carried an exchange time
49-229 s old ('quote 123 s old (max 15 s)', 'quote 229 s old'): no trade and no book change inside the lane's 15 s
freshness rule. A body over 120 s old is labelled KITE_CLOSED by market-data even in session, so the lane said
'not a live feed (KITE_CLOSED)', and after two retries only the generic 'could not read the quote'. The freshness rule
is unchanged (fail closed); the row now says the quote's age and, when the retries end, that the contract's quote did
not change since HH:MM:SS: too thin a contract. Fixed clock, mocked quotes."""
from __future__ import annotations

from datetime import datetime, timedelta

from ideas.ideas.option_lane import check
from shared.contracts.ideas_params import load_params
from shared.session import IST

NOW = datetime(2026, 11, 17, 11, 30, 23, tzinfo=IST)
CLOSE_AT = datetime(2026, 11, 17, 15, 30, tzinfo=IST)
CONTRACT = {"tradingsymbol": "FINNIFTY26DEC28300CE", "lot_size": 60}


def _answer(age_s: float, source: str, at: datetime = NOW):
    leg = {"bidprice": 410.0, "askPrice": 414.0, "openInterest": 60 * 400, "totalTradedVolume": 60 * 500,
           "bidQty": 600, "askQty": 600}
    return ({"source": source, "timestamp": (at - timedelta(seconds=age_s)).isoformat(), "leg": leg}, None)


def test_an_old_quote_labelled_closed_in_session_is_said_by_its_age():
    cfg = check.settings(load_params())
    verdict = check.judge(_answer(123, "KITE_CLOSED"), CONTRACT, NOW, CLOSE_AT, cfg)
    assert not verdict.passed and not verdict.final and verdict.failed == check.PRICE
    assert verdict.words == "Price could not be read: quote 123 s old (max 15 s)"   # was 'not a live feed (KITE_CLOSED)'


def test_a_fresh_quote_from_a_feed_that_is_not_live_still_fails_closed():
    cfg = check.settings(load_params())
    verdict = check.judge(_answer(3, "KITE_CLOSED"), CONTRACT, NOW, CLOSE_AT, cfg)
    assert not verdict.passed and verdict.words == "Price could not be read: not a live feed (KITE_CLOSED)"


def test_when_the_retries_end_the_row_says_the_contract_is_too_thin_and_since_when():
    cfg = check.settings(load_params())
    bar_close = datetime(2026, 11, 17, 11, 30, tzinfo=IST)
    later = bar_close + timedelta(minutes=2, seconds=15)
    stale = check.judge(_answer(123, "KITE_LIVE", later), CONTRACT, later, CLOSE_AT, cfg)
    ended = check.retry_over(stale, bar_close, later, cfg)
    assert ended.final and ended.failed == check.PRICE
    since = (later - timedelta(seconds=123)).strftime("%H:%M:%S")
    assert ended.words == ("Not alerted yet: could not read the quote for 2 min; tried again on a later close "
                           f"(its quote did not change since {since} (123 s, max 15 s): too thin a contract)")
    no_book = check.Verdict(False, check.PRICE, False, "Price could not be read: no bid and ask", {})
    assert check.retry_over(no_book, bar_close, later, cfg).words.endswith("tried again on a later close (no bid and ask)")

"""T-1350 (candidate, config/ideas.yaml staged.cancel_premium_below_stop, default OFF): with it on, a pending staged
idea whose option premium CLOSES at or below the idea's own stop on a closed 1-minute bar before activation is
cancelled (IDEA_CANCELLED reason PREMIUM_BELOW_STOP); off = the old behaviour. Live 22 Oct DRREDDY / PNBHOUSING / LICI
stayed PENDING with the premium under the stop (only the approval-time quote check said 'void'). Synthetic, offline;
expected values come from the scenario definitions, not from the code under test."""
from __future__ import annotations

from datetime import timedelta

import pytest

from ideas.ideas import staged
from ideas.ideas.messages import render
from ideas.ideas.series import Bar
from ideas.tests.test_t361_closed_bar_staged import (CONTRACTS, PREV, SESSIONS, STAGED, h4_session, minute,
                                                            option_series, random_session)

ON = dict(STAGED, cancel_premium_below_stop=True, loss_filters={"mode": "off"})   # T-1006 filters: own test


def _pending_case():
    """A random session whose first staged idea is posted (IDEA) and is still pending one minute later."""
    for seed in range(60):
        bars = random_session(seed)
        options = option_series(bars)
        for idea in staged.simulate_staged("XYZ", PREV, bars, CONTRACTS, options, STAGED):
            posted = next((e for e in idea.events if e.type == "IDEA" and e.detail.get("condition") == "above"), None)
            if posted is None or posted.at > minute(300):
                continue
            return bars, options, idea, posted
    pytest.fail("no fixture session posted an 'above' idea: the T-361 fixture sessions changed")


def _scenario(after_premium):
    """The posted idea's session with the underlying frozen at its posting close afterwards (never crosses the
    invalidation) and the premium replaced after posting by ``after_premium(entry, stop) -> (high, close)``."""
    bars, options, idea, posted = _pending_case()
    cut = next(i for i, b in enumerate(bars) if b.ts + timedelta(minutes=1) > posted.at)
    hold = bars[cut - 1].close
    under = bars[:cut] + [Bar(b.ts, hold, hold, hold, hold, 1000) for b in bars[cut:]]
    entry, stop = posted.price, posted.detail["stop"]

    def premium_of(contract):
        real = options(contract)
        if contract.tradingsymbol != idea.contract["tradingsymbol"]:
            return real
        high, close = after_premium(entry, stop)
        return [b if b.ts < bars[cut].ts else Bar(b.ts, close, max(high, close), min(close, high), close, 100)
                for b in real]
    return under, premium_of, idea.idea_id, posted


def _run(under, premium_of, now=None, params=ON):
    return {i.idea_id: i for i in staged.simulate_staged("XYZ", PREV, under, CONTRACTS, premium_of, params, now=now)}


def test_premium_below_stop_cancels_the_pending_idea():
    under, premium_of, idea_id, posted = _scenario(lambda entry, stop: (stop, stop))   # closes exactly AT the stop
    idea = _run(under, premium_of)[idea_id]
    cancel = idea.events[-1]
    assert idea.status == "CANCELLED" and cancel.type == "IDEA_CANCELLED"
    assert cancel.detail["reason"] == "PREMIUM_BELOW_STOP"
    assert cancel.at == posted.at + timedelta(minutes=1)          # the first closed bar after posting
    assert cancel.detail["premium"] == cancel.detail["stop"] == posted.detail["stop"]
    assert "ACTIVATED" not in [e.type for e in idea.events]
    text = render(idea, cancel)
    assert "at or below the idea's own stop" in text


def test_premium_below_stop_is_decided_on_closed_bars_live_equals_replay():
    under, premium_of, idea_id, posted = _scenario(lambda entry, stop: (stop, round(stop - 0.5, 2)))
    full = _run(under, premium_of)[idea_id].events[-1]
    early = _run(under[: next(i for i, b in enumerate(under) if b.ts + timedelta(minutes=1) > posted.at)],
                 premium_of, now=posted.at + timedelta(seconds=59))
    assert early[idea_id].status == "PENDING"                      # the forming minute is never read
    live = _run(under, premium_of, now=posted.at + timedelta(minutes=1))[idea_id].events[-1]
    assert (live.type, live.at, live.detail["reason"]) == (full.type, full.at, full.detail["reason"])


def test_premium_above_stop_keeps_the_idea_pending():
    under, premium_of, idea_id, _ = _scenario(lambda entry, stop: (round(stop + 0.05, 2), round(stop + 0.05, 2)))
    idea = _run(under, premium_of)[idea_id]
    assert "IDEA_CANCELLED" not in [e.type for e in idea.events]


def test_premium_below_stop_bar_that_trades_the_entry_counts_as_activated():
    # a wide bar: trades the entry (high >= entry) and closes under the stop -> the entry did trade, so ACTIVATED
    under, premium_of, idea_id, _ = _scenario(lambda entry, stop: (entry, round(stop - 0.05, 2)))
    idea = _run(under, premium_of)[idea_id]
    types = [e.type for e in idea.events]
    assert "ACTIVATED" in types and "IDEA_CANCELLED" not in types


def test_premium_below_stop_is_off_by_default_and_off_keeps_the_old_behaviour():
    assert STAGED["cancel_premium_below_stop"] is False
    under, premium_of, idea_id, posted = _scenario(lambda entry, stop: (stop, stop))
    idea = _run(under, premium_of, params=STAGED)[idea_id]
    # the old engine: the idea stays pending under its stop until the 15:00 IDEA_EXPIRED, nothing in between
    assert [e.type for e in idea.events if e.at > posted.at] == ["IDEA_EXPIRED"]


@pytest.mark.parametrize("index", range(len(SESSIONS)))
def test_premium_below_stop_off_parity_with_no_key(index):
    bars = SESSIONS[index]
    options = option_series(bars)
    legacy = {k: v for k, v in STAGED.items() if k != "cancel_premium_below_stop"}
    events = lambda p: [(e.event_id, e.type, e.at, e.price) for i in staged.simulate_staged(  # noqa: E731
        "XYZ", PREV, bars, CONTRACTS, options, p) for e in i.events]
    assert events(STAGED) == events(legacy)
    assert all(e.detail.get("reason") != "PREMIUM_BELOW_STOP"
               for i in staged.simulate_staged("XYZ", PREV, bars, CONTRACTS, options, STAGED) for e in i.events)


def test_premium_below_stop_on_h4_slide_cancels_before_the_underlying_break():
    # the original h4 slide (T-361): with the candidate on, the premium closes under the stop before the underlying
    # closes through the invalidation; off, the H-004 underlying-invalidation cancel stays (test_t361)
    bars = h4_session()
    contracts = [c for c in CONTRACTS if c.option_type == "CE"]
    idea = next(i for i in staged.simulate_staged("XYZ", PREV, bars, contracts, option_series(bars), ON,
                                                  now=minute(150)) if i.family == "STAGED_BREAKOUT")
    posted = next(e.at for e in idea.events if e.type == "IDEA")
    first_break = next(b.ts + timedelta(minutes=1) for b in bars
                       if b.ts + timedelta(minutes=1) > posted and b.close < idea.underlying_invalidation)
    cancel = idea.events[-1]
    assert cancel.type == "IDEA_CANCELLED" and cancel.detail["reason"] == "PREMIUM_BELOW_STOP"
    assert cancel.at < first_break

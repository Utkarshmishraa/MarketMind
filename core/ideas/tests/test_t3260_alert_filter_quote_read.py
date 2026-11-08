"""T-3260 (Muhurat 8 Nov 2026: both live ideas held 'the option's quote could not be read' while market-data quoted them): the alert filter reads the entry quote once before the save when the held one is missing or too old."""
from __future__ import annotations

import asyncio
import math

import pytest

from ideas.alerts import alert_filter as af
from ideas.alerts import filter_facts as ff
from ideas.ideas import liquidity
from ideas.tests.test_monitor_links import at
from ideas.tests.test_t2014_side_cap_and_direction import _config, _option, _screen, store  # noqa: F401
from ideas.tests.test_t3200_alert_filter import inbox_ids, log, quote, switched


def _save(store, idea, reads, when="10:06"):  # noqa: F811
    return store.save_ideas([idea], screen=_screen(idea), detected_at=at(when), quote_reads=reads)


def _symbol(idea) -> str:
    return idea.contract["tradingsymbol"].upper()


def fake_read(monkeypatch, answer=None, error=None):
    """The one waiting read, faked: what it was asked, and its answer (or its failure)."""
    asked: list[list[str]] = []

    async def read(contracts, client_factory=None, **_kw):
        asked.append([c["tradingsymbol"] for c in contracts])
        if error is not None:
            raise error
        return {c["tradingsymbol"]: answer for c in contracts} if answer is not None else {}
    monkeypatch.setattr(liquidity, "prefetch_contract_quotes", read)
    return asked


def test_a_new_contract_with_no_cached_quote_passes_on_the_fresh_read(store, monkeypatch):  # noqa: F811
    _config(monkeypatch)
    switched(monkeypatch, store)
    store.alert_filter_quote = lambda ts: None          # what the live cache held at the save: nothing
    a = _option(1)
    monkeypatch.setattr(ff, "held_quote", lambda ts: None)
    asked = fake_read(monkeypatch, (quote(when="10:06"), None))
    reads = asyncio.run(ff.entry_quotes([a], set(), at("10:06"), af.QUOTE_MAX_AGE_S))
    assert asked == [[_symbol(a)]]
    _save(store, a, reads)
    assert a.idea_id in inbox_ids(store)
    assert log(store, a.idea_id)[0][2] is None


def test_without_the_read_the_same_idea_is_held_unknown(store, monkeypatch):  # noqa: F811
    _config(monkeypatch)
    switched(monkeypatch, store)
    store.alert_filter_quote = lambda ts: None
    a = _option(1)
    _save(store, a, None)
    assert log(store, a.idea_id)[0][2] == "alert_filter:liquidity_unknown"
    assert "no quote held and none read" in a.silent_reasons["*"]["words"]


def test_a_stale_cached_quote_is_replaced_by_the_fresh_read(store, monkeypatch):  # noqa: F811
    _config(monkeypatch)
    switched(monkeypatch, store)
    stale = quote(when="09:30")
    store.alert_filter_quote = lambda ts: stale
    monkeypatch.setattr(ff, "held_quote", lambda ts: stale)
    a = _option(1)
    asked = fake_read(monkeypatch, (quote(when="10:06"), None))
    reads = asyncio.run(ff.entry_quotes([a], set(), at("10:06"), af.QUOTE_MAX_AGE_S))
    assert asked == [[_symbol(a)]]
    _save(store, a, reads)
    assert a.idea_id in inbox_ids(store)


@pytest.mark.parametrize("answer,error,words", [(None, TimeoutError(), "quote read failed: TimeoutError"),
                                                ((None, "Insight not reachable (ConnectError)"), None, "quote read failed: Insight not reachable (ConnectError)")])
def test_a_failed_read_stays_liquidity_unknown_with_its_reason(store, monkeypatch, answer, error, words):  # noqa: F811
    _config(monkeypatch)
    switched(monkeypatch, store)
    store.alert_filter_quote = lambda ts: None
    monkeypatch.setattr(ff, "held_quote", lambda ts: None)
    a = _option(1)
    fake_read(monkeypatch, answer, error)
    reads = asyncio.run(ff.entry_quotes([a], set(), at("10:06"), af.QUOTE_MAX_AGE_S))
    _save(store, a, reads)
    assert a.idea_id not in inbox_ids(store)
    assert log(store, a.idea_id)[0][2] == "alert_filter:liquidity_unknown"
    assert words in a.silent_reasons["*"]["words"] and words in a.silent_reasons["*"]["why"]
    assert a.silent_reasons["*"]["words"].startswith(af.reason_words("alert_filter:liquidity_unknown"))


def test_a_read_that_comes_back_too_old_still_fails_closed_and_says_how_old(store, monkeypatch):  # noqa: F811
    _config(monkeypatch)
    switched(monkeypatch, store)
    store.alert_filter_quote = lambda ts: None
    a = _option(1)
    _save(store, a, {_symbol(a): (quote(when="09:30"), None)})
    assert log(store, a.idea_id)[0][2] == "alert_filter:liquidity_unknown"
    assert "2160 s from the alert" in a.silent_reasons["*"]["words"]


def test_a_fresh_cached_quote_is_not_read_again_and_decides_as_before(store, monkeypatch):  # noqa: F811
    _config(monkeypatch)
    switched(monkeypatch, store)
    held = quote(90, 110)                                # fresh but wide: the held quote decides, a read would not be asked
    store.alert_filter_quote = lambda ts: held
    monkeypatch.setattr(ff, "held_quote", lambda ts: held)
    a = _option(1)
    asked = fake_read(monkeypatch, (quote(when="10:06"), None))
    reads = asyncio.run(ff.entry_quotes([a], set(), at("10:06"), af.QUOTE_MAX_AGE_S))
    assert asked == [] and reads == {}
    _save(store, a, {_symbol(a): (quote(when="10:06"), None)})   # even a handed tighter read never replaces a fresh held quote
    assert log(store, a.idea_id)[0][2] == "alert_filter:liquidity"


def test_only_new_option_entries_that_may_sound_are_read(monkeypatch):
    monkeypatch.setattr(ff, "held_quote", lambda ts: None)
    asked = fake_read(monkeypatch, (quote(when="10:06"), None))
    judged, quiet, seen = _option(1), _option(2), _option(3)
    quiet.notify = False
    asyncio.run(ff.entry_quotes([judged, quiet, seen], {e.event_id for e in seen.events}, at("10:06"), af.QUOTE_MAX_AGE_S))
    assert asked == [[_symbol(judged)]]


def test_the_quote_age_is_either_way_and_a_stamp_without_its_zone_is_unknown():
    assert ff.quote_age_s(quote(when="10:05"), at("10:06")) == 60
    assert ff.quote_age_s(quote(when="10:07"), at("10:06")) == 60      # a quote stamped after the decision is as close as one before
    assert ff.quote_age_s(quote(when="10:09"), at("10:06")) == 180
    naive = {**quote(), "timestamp": at("10:05").replace(tzinfo=None).isoformat()}
    assert ff.quote_age_s(naive, at("10:06")) is None
    got = ff.quote_facts(naive, 100, at("10:06"), 120)               # it used to raise TypeError inside the save
    assert math.isnan(got["half_spread"])
    assert math.isnan(ff.quote_facts(quote(when="10:09"), 100, at("10:06"), 120)["half_spread"])
    assert not math.isnan(ff.quote_facts(quote(when="10:07"), 100, at("10:06"), 120)["half_spread"])

"""T-4271 (live review 20 Nov 2026, closed market): Portfolio risk said "Kite's margin for these legs is being read" and never
finished, while Strategies showed "Margin now Rs 33,840" and its cards a margin equal to the premium paid. Root causes:
(1) a margin read that failed with anything but an HTTP error ended its background thread without an answer, so the block
said "being read" for good; it now ends as "not read" with the reason. (2) Two honest Kite calculations were shown under
one word: the top figure sends no price (Kite uses the market price now), a card prices each leg at its entry price
(strategy_workbench.leg); each now says which. Fixed values (SIMULATED); no network."""
from __future__ import annotations

from trades import hedges, kite_calcs
from trades.kite_calcs import BasketMargins
from trades.tests.test_t3397_kite_calcs import _items


def test_a_margin_read_that_fails_unexpectedly_ends_as_not_read_never_as_being_read_for_good(monkeypatch):
    def boom(*_a, **_k):
        raise RuntimeError("unexpected body")
    margins = BasketMargins(spawn=lambda fn: fn(), clock=lambda: 0.0)
    monkeypatch.setattr(BasketMargins, "_read", boom)
    items = _items()
    groups = hedges.annotate(items)
    margins.annotate(groups, items)                  # starts the read; it fails inside the background thread
    second = margins.annotate(groups, items)
    assert {g["margin"]["state"] for g in second} == {"not_read"}
    assert all("being read" not in str(g["margin"].get("reason")) for g in second)


def test_the_margin_block_says_it_is_priced_at_the_market_price_now():
    block = kite_calcs.margin_block({"initial": 100.0, "final": 90.0, "benefit": 10.0}, pair=False)
    assert "at the market price now" in block["basis"]

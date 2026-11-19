"""T-3785: the co-pilot prices an open option off its expiry's forward (put-call parity, via market-data's chain) and says what it
priced off. Fixed IST clock (Monday 23 Nov 2026, 11:00); fake chain reader and fake monotonic clock; no network, no Kite.
Fails on the old code: the co-pilot always priced off the spot at the rate and said nothing about it (no price_basis)."""
from __future__ import annotations

from trades import copilot, option_forwards
from trades.tests.test_t3756_copilot import NOW, item
from trades.view_parts import open_row

# the item's spot is 60000; a parity value 900 points under it is a forward below the spot carried at the rate
CHAIN = {"symbol": "BANKNIFTY", "expiry": "2026-12-29", "iv_spot": 59100.0}


def block(forwards=None, **kw):
    it = item(**kw)
    return copilot.block(open_row(it), it, NOW, None, forwards)


class FakeChains:
    def __init__(self, chain):
        self.chain, self.calls, self.at = chain, [], 0.0

    def read(self, symbol, expiry):
        self.calls.append((symbol, expiry))
        return self.chain

    def clock(self):
        return self.at


def forwards_with(chain):
    fake = FakeChains(chain)
    return option_forwards.ChainForwards(reader=fake.read, monotonic=fake.clock), fake


def test_without_a_chain_the_option_is_priced_off_the_spot_and_says_it_is_approximate():
    out = block()
    assert "approximate" in out["price_basis"] and "spot" in out["price_basis"]
    assert "approximate" in out["decay"]["basis"]


def test_a_chain_with_the_parity_value_prices_off_the_expiry_forward_and_changes_the_figures():
    old = block()
    forwards, fake = forwards_with(CHAIN)
    new = block(forwards)
    assert "put-call parity" in new["price_basis"] and "approximate" not in new["price_basis"]
    assert fake.calls == [("BANKNIFTY", "2026-12-29")]
    # a forward below the spot carried at the rate (dividends / basis) is a different underlying: a different IV, delta, decay
    assert new["decay"]["per_day_rupees"] != old["decay"]["per_day_rupees"]
    assert new["distance"]["to_stop"]["underlying_points"] != old["distance"]["to_stop"]["underlying_points"]
    assert new["decay"]["per_day_rupees"] < 0 and "put-call parity" in new["decay"]["basis"]


def test_a_chain_of_another_expiry_is_not_used():
    forwards, _ = forwards_with({**CHAIN, "expiry": "2026-12-01"})
    assert "approximate" in block(forwards)["price_basis"]


def test_an_unreadable_chain_leaves_the_spot_basis_and_the_figures_of_before():
    forwards, _ = forwards_with(None)
    out, old = block(forwards), block()
    assert "approximate" in out["price_basis"]
    assert out["decay"]["per_day_rupees"] == old["decay"]["per_day_rupees"]


def test_a_chain_read_is_reused_for_the_reuse_time_even_when_it_failed():
    forwards, fake = forwards_with(None)
    block(forwards)
    block(forwards)
    assert len(fake.calls) == 1                       # the failure is kept: a down market-data is not asked on every build
    fake.at = option_forwards.REUSE_S + 1
    block(forwards)
    assert len(fake.calls) == 2


def test_a_future_has_no_price_basis():
    out = block(kind="FUTURES", tradingsymbol="BANKNIFTY26DECFUT", option_type=None, strike=None, ltp=60000.0,
                avg_price=59800.0, levels={"stop": 59500.0, "targets": [60400.0]}, risk_now={"stop": 59500.0})
    assert "price_basis" not in out


def test_the_trades_view_hands_its_forwards_to_each_co_pilot(monkeypatch):
    from trades import trades_view
    seen = {}

    def fake_block(row, it, now, schedule=None, forwards=None):
        seen["forwards"] = forwards
        return {}
    monkeypatch.setattr(trades_view.copilot, "block", fake_block)
    marker = object()
    view = trades_view.TradesView.__new__(trades_view.TradesView)
    view.forwards = marker
    view._with_copilot(item(), None, NOW)
    assert seen["forwards"] is marker

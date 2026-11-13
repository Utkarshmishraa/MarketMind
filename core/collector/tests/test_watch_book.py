"""DF-4 / T-808 phase 2: a watched full-mode packet keeps its best bid / ask, day volume and open interest, so the
Orchestrator can judge an idea contract's liquidity from the WebSocket instead of a REST quote. Missing or bad values
are left out, never guessed. SIMULATED packets only."""
import asyncio

from collector import collector as col

try:
    from .fake_ticker import ist, kite_tick
    from .test_collector import make, run_with, until
    from .test_watch_ticks import WatchTicker
except ImportError:                                                     # pragma: no cover
    from fake_ticker import ist, kite_tick
    from test_collector import make, run_with, until
    from test_watch_ticks import WatchTicker


def full(token, ltp, bid, ask, volume=None, oi=None):
    d = kite_tick(token, ist(2026, 10, 15, 10, 0, 1), ltp, volume=volume)
    d["depth"] = {"buy": [{"price": bid, "quantity": 650, "orders": 3}] + [{"price": 0, "quantity": 0, "orders": 0}] * 4,
                  "sell": [{"price": ask, "quantity": 325, "orders": 2}] + [{"price": 0, "quantity": 0, "orders": 0}] * 4}
    if oi is not None:
        d["oi"] = oi
    return d


# T-1148: every packet here carries the day's ohlc (open = high = low = 101.0, the fake ticker's), kept as day_*
DAY = {"day_open": 101.0, "day_high": 101.0, "day_low": 101.0}


def test_book_reads_the_top_of_depth_volume_and_oi():
    assert col._book(full(1, 101.0, 100.5, 101.5, volume=1_300_000, oi=650_000)) == \
        {"bid": 100.5, "ask": 101.5, "bid_qty": 650, "ask_qty": 325, "volume": 1_300_000, "oi": 650_000, **DAY}   # T-3514: with the best quantities


def test_book_leaves_out_what_the_packet_does_not_carry():
    assert col._book(kite_tick(1, None, 101.0)) == DAY                      # ltp/quote packet: no depth, no oi
    empty = full(1, 101.0, 0, 0, volume=0, oi=0)                            # no resting orders; zero volume / oi is real
    assert col._book(empty) == {"volume": 0, "oi": 0, **DAY}
    bad = full(1, 101.0, float("nan"), True, volume=-5, oi=float("inf"))
    assert col._book(bad) == DAY
    no_qty = full(1, 101.0, 100.5, 101.5)
    no_qty["depth"]["buy"][0]["quantity"] = 0                               # a price with no quantity is not a bid
    assert col._book(no_qty) == {"ask": 101.5, "ask_qty": 325, **DAY}


def test_watch_view_carries_the_book(tmp_path):
    port = WatchTicker()
    c, _, _ = make(tmp_path, port=port)

    async def drive():
        assert await until(lambda: port.running)
        c.want([11415554], tier="C")
        assert await until(lambda: port.subs == [[11415554]])
        seq = c.watch_seq
        port.push([full(11415554, 167.15, 167.0, 167.3, volume=845_000, oi=1_234_500)])
        await asyncio.wait_for(c.wait_watch(seq, timeout=2), 2)
        tick = c.watch_view([11415554])["ticks"]["11415554"]
        assert (tick["ltp"], tick["bid"], tick["ask"], tick["volume"], tick["oi"]) == (167.15, 167.0, 167.3, 845_000, 1_234_500)
        assert (tick["bid_qty"], tick["ask_qty"]) == (650, 325)   # T-3514: the lane's depth check reads them

    asyncio.run(run_with(c, lambda _t: None, drive))

"""T-1148 (owner 24 Oct 2026: quotes come from the stream first): the engine view market-data's /quotes reads.

A universe (pinned) token's latest packet is kept without a read lease, so the FIRST quote read of NIFTY 50 or a
universe stock is answered from the stream (old code: the packet was kept only while a reader leased it, so a first
read, or a read after a 30 s pause, went to Kite REST); the view says the per-symbol liveness window readers apply to
a quiet token; a packet carries the day's open / high / low for the Kite /quote ohlc. SIMULATED ticks only."""
import asyncio

from collector.collector import _book

try:
    from .fake_ticker import ist, kite_tick
    from .test_collector import make, run_with, until
    from .test_watch_ticks import WatchTicker
except ImportError:                                                     # pragma: no cover
    from fake_ticker import ist, kite_tick
    from test_collector import make, run_with, until
    from test_watch_ticks import WatchTicker

NIFTY = 99   # pinned in the test universe (test_collector.UNI)


def test_a_pinned_tokens_packet_is_kept_without_a_reader_lease(tmp_path):
    port = WatchTicker()
    c, _, _ = make(tmp_path, port=port)
    seen = {}

    async def drive():
        assert await until(lambda: port.running)
        seq = c.watch_seq
        port.push([kite_tick(NIFTY, ist(2026, 10, 26, 11, 30, 1), 25010.5)])     # nobody has read NIFTY yet
        assert await until(lambda: str(NIFTY) in c.watch_view([NIFTY])["ticks"])
        seen["ltp"] = c.watch_view([NIFTY])["ticks"][str(NIFTY)]["ltp"]
        seen["woke"] = c.watch_seq != seq                                        # unread packets wake no reader
        c.want([NIFTY], lease_s=0.0, tier="V")
        c._apply_watch()                                                         # the read lease ran out
        seen["after"] = str(NIFTY) in c.watch_view([NIFTY])["ticks"]

    asyncio.run(run_with(c, lambda _: None, drive))
    assert seen == {"ltp": 25010.5, "woke": False, "after": True}


def test_the_view_carries_the_quiet_window_and_the_day_range():
    tick = {"ohlc": {"open": 101.0, "high": 104.0, "low": 99.5, "close": 100.0}, "volume_traded": 5,
            "depth": {"buy": [{"price": 102.0, "quantity": 10}], "sell": [{"price": 102.5, "quantity": 5}]}}
    assert _book(tick) == {"bid": 102.0, "ask": 102.5, "bid_qty": 10, "ask_qty": 5, "volume": 5, "prev_close": 100.0,
                           "day_open": 101.0, "day_high": 104.0, "day_low": 99.5}
    assert _book({"ohlc": {"open": 0, "close": None}}) == {}                    # never a guessed value


def test_watch_state_names_the_per_symbol_liveness_window(tmp_path):
    c, _, _ = make(tmp_path, port=WatchTicker())
    assert c.watch_state()["symbol_live_after_s"] == c._symbol_live_after

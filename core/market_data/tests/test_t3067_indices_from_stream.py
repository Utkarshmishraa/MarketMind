"""T-3067 (6 Nov: NSE:NIFTY 50 + 54 names went through a Kite REST quote every 11-15 s in the urgent lane): the index list
(indices, India VIX, the NIFTY 50 constituents for breadth) is read stream first, the /quotes way (T-1148); only the names
the stream does not answer go to Kite REST. SIMULATED Kite and engine ticks; no network, no orders."""
import asyncio

from market_data import chain as chain_mod

try:
    from .test_t1148_stream_quotes import INFY, NIFTY, Kite, packet, setup, view
except ImportError:                                                     # pragma: no cover
    from test_t1148_stream_quotes import INFY, NIFTY, Kite, packet, setup, view


def test_index_list_takes_streamed_names_from_the_stream_and_only_the_rest_from_rest(monkeypatch):
    data, kite, asked = setup(monkeypatch, view({NIFTY: packet(0.4, ltp=25010.5), INFY: packet(1.2)}), Kite())
    data.symbols = {"NIFTY": {"zerodha_symbol": "NSE:NIFTY 50", "display_name": "NIFTY 50"}}
    data.constituents = ["NSE:INFY", "NSE:ODDLOT"]
    out = asyncio.run(data._build_indices())
    # old code: one REST call of every name; T-3660: the other recorded indices ride on the same read
    assert kite.calls == [[chain_mod.VIX, "NSE:ODDLOT", *chain_mod.other_index_names(data.symbols, {})]]
    row = out["indices"][0]
    assert row["last"] == 25010.5 and row["previous_close"] == 1500.0 and row["high"] == 1525.0
    assert out["vix"]["current"] is not None                       # REST answered the name the stream did not hold
    assert out["breadth"]["constituents_quoted"] == 2 and out["breadth"]["advances"] == 2


def test_index_list_without_the_stream_is_one_rest_read_as_before(monkeypatch):
    data, kite, _ = setup(monkeypatch, None, Kite())
    data.engine_ticks = None
    data.symbols = {"NIFTY": {"zerodha_symbol": "NSE:NIFTY 50", "display_name": "NIFTY 50"}}
    data.constituents = ["NSE:INFY"]
    out = asyncio.run(data._build_indices())
    assert kite.calls == [["NSE:NIFTY 50", chain_mod.VIX, "NSE:INFY", *chain_mod.other_index_names(data.symbols, {})]]
    assert out["indices"][0]["last"] is not None


def test_one_slow_engine_read_skips_the_stream_for_seconds_not_half_a_minute(monkeypatch):
    """Live 16 Nov 09:15-09:31: the index list's 60 names went to one Kite REST quote in three ~30 s bursts while every
    other read was answered by the stream. Old code: one engine read slower than ENGINE_TICK_TIMEOUT skipped the engine
    for ENGINE_RETRY (30 s), so every index-list build of that half minute was a REST read of all its names."""
    data, kite, _ = setup(monkeypatch, view({NIFTY: packet(0.4, ltp=25010.5), INFY: packet(1.2)}), Kite())
    data.symbols = {"NIFTY": {"zerodha_symbol": "NSE:NIFTY 50", "display_name": "NIFTY 50"}}
    data.constituents = ["NSE:INFY"]
    good, clock = data.engine_ticks, [1000.0]
    monkeypatch.setattr(chain_mod.time, "monotonic", lambda: clock[0])

    async def slow(tokens, tier="C"):
        raise TimeoutError
    data.engine_ticks = slow
    asyncio.run(data._build_indices())                                   # the busy moment: REST answers this build
    assert len(kite.calls) == 1 and data.quote_counts["engine_slow"] == 1
    data.engine_ticks = good
    clock[0] += chain_mod.ENGINE_SLOW_RETRY + 1                          # the next build, seconds later
    kite.calls.clear()
    asyncio.run(data._build_indices())
    assert "NSE:NIFTY 50" not in [n for call in kite.calls for n in call] and "NSE:INFY" not in kite.calls[0]

    async def down(tokens, tier="C"):
        raise OSError("engine down")
    data.engine_ticks = down
    asyncio.run(data._build_indices())                                   # a failed engine is still skipped 30 s
    assert data.quote_counts["engine_failed"] == 1
    assert data._engine_down_until == clock[0] + chain_mod.ENGINE_RETRY

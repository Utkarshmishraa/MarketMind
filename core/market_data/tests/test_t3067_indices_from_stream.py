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

"""T-3660 (owner 16 Nov 2026: "FINNIFTY, MIDCPNIFTY, SENSEX and the other recorded indices are nowhere visible"): the
index list also carries every other recorded index (shared.contracts.kite_names) in ``other_indices``: on the same one
Kite read (no extra call), labelled row by row, a name Kite does not answer left without a price, and never deciding
the payload's label the engines and gates read. Old code: only the four option indices were quoted. SIMULATED Kite."""
import asyncio
from datetime import datetime

from market_data import chain as chain_mod
from shared.contracts.kite_names import INDEX_SPOT_NAMES

try:
    from .test_t1148_stream_quotes import Kite, setup
except ImportError:                                                     # pragma: no cover
    from test_t1148_stream_quotes import Kite, setup

OPTION = {"NIFTY": {"zerodha_symbol": "NSE:NIFTY 50", "display_name": "NIFTY 50"},
          "BANKNIFTY": {"zerodha_symbol": "NSE:NIFTY BANK", "display_name": "BANK NIFTY"}}


def test_other_index_names_are_every_recorded_index_without_a_chain():
    other = chain_mod.other_index_names(OPTION, {c["zerodha_symbol"]: None for c in OPTION.values()})
    assert [root for root, _ in other.values()] == [r for r in INDEX_SPOT_NAMES if r not in OPTION]
    assert other["BSE:SENSEX"] == ("SENSEX", "SENSEX") and other["BSE:SNSX50"] == ("SENSEX50", "SNSX50")
    assert other["NSE:NIFTY FPI 150"] == ("NIFTYFPI", "NIFTY FPI 150")


def test_the_index_list_carries_every_other_index_on_the_same_one_read(monkeypatch):
    data, kite, _ = setup(monkeypatch, None, Kite())
    data.engine_ticks = None
    data.symbols, data.constituents = dict(OPTION), []
    out = asyncio.run(data._build_indices())
    assert kite.calls == [["NSE:NIFTY 50", "NSE:NIFTY BANK", chain_mod.VIX, *chain_mod.other_index_names(OPTION, {})]]
    assert [r["symbol"] for r in out["indices"]] == ["NIFTY", "BANKNIFTY"]
    assert [r["symbol"] for r in out["other_indices"]] == [r for r in INDEX_SPOT_NAMES if r not in OPTION]
    assert all(r["last"] is not None and r["source"] for r in out["other_indices"])


def test_an_index_kite_does_not_answer_has_no_price_and_the_option_indices_stay_whole(monkeypatch):
    class Partial(Kite):
        async def quote(self, names):
            body = await super().quote(names)
            return {n: q for n, q in body.items() if not n.startswith("BSE:")}   # Kite omits a name it cannot quote
    data, _, _ = setup(monkeypatch, None, Partial())
    data.engine_ticks = None
    data.symbols, data.constituents = dict(OPTION), []
    out = asyncio.run(data._build_indices())
    assert [r["last"] is not None for r in out["indices"]] == [True, True]
    by = {r["symbol"]: r for r in out["other_indices"]}
    assert by["SENSEX"]["last"] is None and by["SENSEX50"]["last"] is None   # no price: the screen says "not recorded"
    assert by["NIFTYNXT50"]["last"] is not None


def test_a_stale_other_index_never_makes_the_payload_stale(monkeypatch):
    now = datetime(2026, 11, 16, 11, 0, tzinfo=chain_mod.IST)
    payload = {"indices": [{"symbol": "NIFTY", "timestamp": now.strftime("%Y-%m-%d %H:%M:%S")}],
               "other_indices": [{"symbol": "NIFTYFPI", "timestamp": "2026-11-16 09:00:00"}]}
    monkeypatch.setattr(chain_mod, "market_session", lambda _now=None: {"is_market_open": True})
    out = chain_mod.label_indices(payload, now)
    assert out["source"] == chain_mod.SOURCE_LIVE
    assert out["other_indices"][0]["source"] == chain_mod.SOURCE_STALE

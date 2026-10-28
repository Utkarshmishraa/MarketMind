"""T-1148 (owner 24 Oct 2026: "lets get data from stream as that's more reliable and fast"): market-data's /quotes
answers every stock / index the engine stream holds from its packet with NO Kite REST call; a quiet instrument on a
connected stream keeps its last price labelled "last trade HH:MM" (not stale, not re-fetched); only instruments not on
the stream go to Kite REST, in the background, never holding a reader behind Kite. The option-quote route (the
decisions gate's input) still sends a quiet contract to REST: approving needs a recent full book or a fresh REST read.
SIMULATED Kite, SIMULATED engine ticks; no network, no orders."""
import asyncio
import time
from datetime import datetime, timedelta

from fastapi.testclient import TestClient

import stream_quote
from insight_data import chain as chain_mod
from insight_data.api import create_app
from insight_data.chain import InsightData
from insight_data.domain.chain_view import FEED_REST, FEED_WS
from insight_data.options import IST
from insight_data.snapshots import SnapshotStore
import pytest

pytestmark = pytest.mark.timing   # T-1709: asserts wall-clock time; the release gate runs it in the serial phase

try:
    from .test_option_quote import NOW as OPT_NOW, StockKite
except ImportError:                                                     # pragma: no cover
    from test_option_quote import NOW as OPT_NOW, StockKite

NOW = datetime(2026, 10, 26, 11, 0, tzinfo=IST)   # Monday 26 Oct 2026, in session
NIFTY, INFY, ODD = 256265, 408065, 999001          # SIMULATED tokens (NIFTY 50, a universe stock, an off-stream stock)


class Kite:
    """SIMULATED Kite: the NSE dump (indices included) and a REST /quote that counts calls and can be slow."""
    last_error = None

    def __init__(self, delay: float = 0.0):
        self.calls: list[list[str]] = []
        self.delay = delay

    async def instruments(self, exchange="NSE"):
        return [{"instrument_token": str(NIFTY), "tradingsymbol": "NIFTY 50", "segment": "INDICES"},
                {"instrument_token": str(INFY), "tradingsymbol": "INFY", "segment": "NSE"},
                {"instrument_token": str(ODD), "tradingsymbol": "ODDLOT", "segment": "NSE"}]

    async def quote(self, names):
        self.calls.append(list(names))
        if self.delay:
            await asyncio.sleep(self.delay)
        return {n: {"last_price": 50.0 + len(self.calls), "timestamp": "2026-10-26 10:59:59", "ohlc": {"close": 49.0}}
                for n in names}


def packet(age: float, ltp: float = 1520.5, at: datetime | None = None, **over) -> dict:
    at = at or NOW - timedelta(seconds=age)
    row = {"ltp": ltp, "exchange_ts": at.isoformat(), "last_trade_ts": (at - timedelta(seconds=1)).isoformat(),
           "age_s": age, "bid": ltp - 0.5, "ask": ltp + 0.5, "volume": 1_234_567, "prev_close": 1500.0,
           "day_open": 1505.0, "day_high": 1525.0, "day_low": 1498.0}
    row.update(over)
    return row


def view(ticks: dict, connected=True, held=None) -> dict:
    return {"ws": {"state": "connected" if connected else "reconnecting", "connected": connected,
                   "symbol_live_after_s": 180.0},
            "ticks": {str(k): v for k, v in ticks.items()},
            "subscribed": sorted(ticks) if held is None else held}


def setup(monkeypatch, body: dict | None, kite: Kite | None = None):
    monkeypatch.setattr(chain_mod, "datetime", type("D", (datetime,), {"now": staticmethod(lambda tz=None: NOW)}))
    kite = kite or Kite()
    data = InsightData(kite, ttl=3.0)
    asked = []

    async def engine_ticks(tokens, tier="C"):
        asked.append((list(tokens), tier))
        return body or {}

    data.engine_ticks = engine_ticks
    return data, kite, asked


def test_a_stream_answered_quote_never_calls_kite_rest(monkeypatch):
    """Old code: every /quotes read was one Kite /quote call (16,103 quote-class calls on 23 Oct)."""
    data, kite, asked = setup(monkeypatch, view({NIFTY: packet(0.4, ltp=25010.5), INFY: packet(1.2)}))
    out = asyncio.run(data.quotes(["NSE:NIFTY 50", "NSE:INFY"]))
    assert kite.calls == [] and out["pending"] == []
    assert asked == [([NIFTY, INFY], "V")]                 # one engine read; tier V keeps an off-universe stock leased
    q = out["quotes"]["NSE:INFY"]
    assert out["feeds"] == {"NSE:NIFTY 50": FEED_WS, "NSE:INFY": FEED_WS}
    assert q["last_price"] == 1520.5 and q["ohlc"] == {"open": 1505.0, "high": 1525.0, "low": 1498.0, "close": 1500.0}
    assert q["net_change"] == 20.5 and q["volume"] == 1_234_567 and isinstance(q["volume"], int)
    assert q["timestamp"] == (NOW - timedelta(seconds=1.2)).isoformat()   # the packet's own exchange time
    assert q["depth"]["buy"][0]["price"] == 1520.0 and q["stream"]["state"] == "LIVE"


def test_a_quiet_instrument_on_a_connected_stream_is_labelled_last_trade_not_refetched(monkeypatch):
    """No packet for 95 s, the socket connected and holding it: its last price stands, "last trade HH:MM"."""
    data, kite, _ = setup(monkeypatch, view({INFY: packet(95.0)}))
    out = asyncio.run(data.quotes(["NSE:INFY"]))
    q = out["quotes"]["NSE:INFY"]
    assert kite.calls == []                                  # old code: Kite REST
    assert q["feed"] == FEED_WS and q["stream"]["state"] == stream_quote.QUIET
    assert q["stream"]["label"] == "last trade 10:58 · Kite stream (no update since)"
    assert q["timestamp"] == (NOW - timedelta(seconds=95)).isoformat()    # never presented as a new update


def test_a_quiet_instrument_the_stream_cannot_vouch_for_goes_to_rest(monkeypatch):
    for body in (view({INFY: packet(95.0)}, connected=False),             # socket down
                 view({INFY: packet(95.0)}, held=[]),                     # the socket no longer holds it
                 view({INFY: packet(400.0)}),                             # beyond the 180 s liveness window
                 view({INFY: packet(95.0, at=NOW - timedelta(days=1))})):  # yesterday's packet
        data, kite, _ = setup(monkeypatch, body)
        out = asyncio.run(data.quotes(["NSE:INFY"]))
        assert kite.calls == [["NSE:INFY"]] and out["feeds"]["NSE:INFY"] == FEED_REST, body


def test_an_off_stream_instrument_is_fetched_in_the_background_never_holding_the_reader(monkeypatch):
    """Old code: the reader waited for Kite (the quote class queued: /quotes averaged 3.6 s on 23 Oct)."""
    kite = Kite(delay=1.0)
    data, _, _ = setup(monkeypatch, view({INFY: packet(0.5)}), kite)

    async def run():
        first = await data.quotes(["NSE:INFY", "NSE:ODDLOT"], wait=0)       # nothing held yet: pending, not waited
        assert first["pending"] == ["NSE:ODDLOT"] and first["feeds"] == {"NSE:INFY": FEED_WS}
        await asyncio.sleep(1.1)                                            # the background refresh lands
        data._rest_bodies["NSE:ODDLOT"] = (time.monotonic() - 5.0, data._rest_bodies["NSE:ODDLOT"][1])
        t = time.perf_counter()
        second = await data.quotes(["NSE:INFY", "NSE:ODDLOT"])              # held body answered at once ...
        took = time.perf_counter() - t
        await asyncio.sleep(1.1)
        return first, second, took

    _first, second, took = asyncio.run(run())
    assert took < 0.3, took
    assert second["quotes"]["NSE:ODDLOT"]["last_price"] == 51.0 and second["feeds"]["NSE:ODDLOT"] == FEED_REST
    assert kite.calls == [["NSE:ODDLOT"], ["NSE:ODDLOT"]]                   # ... while ONE refresh ran behind it; INFY never


def test_the_first_read_of_an_off_stream_instrument_waits_only_a_bounded_time(monkeypatch):
    data, kite, _ = setup(monkeypatch, None, Kite(delay=5.0))
    t = time.perf_counter()

    async def run():
        out = await data.quotes(["NSE:ODDLOT"], wait=0.2)
        return out

    out = asyncio.run(run())
    assert time.perf_counter() - t < 1.0 and out["pending"] == ["NSE:ODDLOT"] and kite.calls == [["NSE:ODDLOT"]]


def test_the_option_quote_route_still_sends_a_quiet_contract_to_rest(monkeypatch):
    """Approving needs a recent full book or a fresh REST read (T-1148 item 2): the gate's route reads LIVE only."""
    monkeypatch.setattr(chain_mod, "datetime", type("D", (datetime,), {"now": staticmethod(lambda tz=None: OPT_NOW)}))
    kite = StockKite()
    data = InsightData(kite, ttl=3.0)
    quiet = packet(95.0, ltp=21.55, at=OPT_NOW - timedelta(seconds=95), oi=1_260_000)

    async def engine_ticks(tokens):
        return view({1: quiet})
    data.engine_ticks = engine_ticks
    out = asyncio.run(data.option_quotes(["RELIANCE26OCT1400CE"]))
    assert kite.quotes == [["NFO:RELIANCE26OCT1400CE"]]
    assert out["quotes"]["RELIANCE26OCT1400CE"]["feed"] == FEED_REST

def test_the_quotes_route_reports_who_answered(monkeypatch, tmp_path):
    data, kite, _ = setup(monkeypatch, view({INFY: packet(0.5), NIFTY: packet(120.0, ltp=25000.0)}))
    client = TestClient(create_app(data=data, store=SnapshotStore(tmp_path / "s.db"), record=False))
    body = client.get("/api/market/quotes", params=[("symbols", "NSE:INFY"), ("symbols", "NSE:NIFTY 50")]).json()
    assert body["provider"] == "KITE" and body["feeds"] == {"NSE:INFY": FEED_WS, "NSE:NIFTY 50": FEED_WS}
    assert kite.calls == []
    health = client.get("/health").json()["quotes_answered_by"]
    assert health["stream_live"] == 1 and health["stream_quiet"] == 1 and health["rest"] == 0


# ── the one rule (shared with decisions: orchestrator/ideas/ws_quotes.py) ──────────────────────────────────────────
def test_stream_quote_rule():
    v = view({1: packet(3.0), 2: packet(60.0), 3: packet(200.0)})
    assert stream_quote.state(v, 1, NOW) == ("LIVE", None)
    assert stream_quote.state(v, 2, NOW) == ("QUIET", None)
    assert stream_quote.state(v, 3, NOW)[0] is None
    assert stream_quote.state(v, 4, NOW)[0] is None                       # no packet
    assert stream_quote.state({"ticks": {"2": packet(60.0)}}, 2, NOW)[0] is None   # no socket state: cannot vouch
    assert stream_quote.state(view({2: packet(60.0)}, connected=False), 2, NOW)[0] is None
    assert stream_quote.state(view({1: packet(3.0)}, connected=False), 1, NOW)[0] == "LIVE"   # received 3 s ago

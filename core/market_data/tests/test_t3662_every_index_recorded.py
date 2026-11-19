"""T-3662 (owner 16 Nov 2026: "all index option details must be stored ... no restriction on any index"). SIMULATED Kite
payloads, no network. Every old-code failure is named in the test's docstring."""
import asyncio
from datetime import datetime

from market_data import chain as chain_mod, record_budget
from market_data.chain import InsightData, chain_symbols
from market_data.options import IST
from shared.contracts.kite_names import BSE_INDEX_ROOTS, INDEX_SPOT_NAMES, chain_exchange, chain_root

NOW = datetime(2026, 10, 5, 11, 0, tzinfo=IST)


def test_every_index_with_options_has_a_recorded_chain():
    """Old code: chains only for rows with option_root (NIFTY, BANKNIFTY, FINNIFTY, MIDCPNIFTY); SENSEX, BANKEX,
    NIFTYNXT50, NIFTYFPI and SENSEX50 were never recorded."""
    assert set(chain_symbols()) == set(INDEX_SPOT_NAMES)


def test_recorder_default_list_is_every_chain_index(monkeypatch):
    """Old code: INSIGHT_SNAPSHOT_SYMBOLS defaulted to the four NSE indices."""
    import importlib

    from market_data import snapshots
    monkeypatch.delenv("INSIGHT_SNAPSHOT_SYMBOLS", raising=False)
    try:
        assert importlib.reload(snapshots).SYMBOLS == chain_symbols()
    finally:
        importlib.reload(snapshots)


def test_bse_indices_use_the_bfo_exchange():
    """Old code: no chain_exchange; chain.py read only the NFO list."""
    data = InsightData(FakeBfoKite(), ttl=0)
    assert {s: data.symbols[s]["option_exchange"] for s in BSE_INDEX_ROOTS} == {s: "BFO" for s in BSE_INDEX_ROOTS}
    assert data.symbols["NIFTYNXT50"]["option_exchange"] == "NFO" and data.symbols["NIFTY"]["option_exchange"] == "NFO"
    assert chain_root({"segment": "INDEX", "kite_option_name": "SENSEX"}) == "SENSEX"
    assert chain_root({"segment": "EQUITY", "option_root": "X"}) is None
    assert chain_exchange({"segment": "INDEX", "kite_option_name": "BANKEX"}) == "BFO"


class FakeBfoKite:
    """SIMULATED Kite: two SENSEX strikes on BFO, one expiry; the NFO list holds none."""
    last_error = None
    asked: list

    def __init__(self):
        self.asked = []

    async def instruments(self, exchange="NFO"):
        if exchange != "BFO":
            return []
        return [{"name": "SENSEX", "instrument_type": t, "segment": "BFO-OPT", "expiry": "2026-10-08", "strike": str(k),
                 "tradingsymbol": f"SENSEX26O08{k}{t}", "instrument_token": f"9{k}{t}", "lot_size": "20"}
                for k in (81500, 81600) for t in ("CE", "PE")]

    async def quote(self, names):
        self.asked += list(names)
        out = {}
        for n in names:
            if n == "BSE:SENSEX":
                out[n] = {"last_price": 81520.0, "timestamp": "2026-10-05 10:59:58"}
            elif n.startswith("BFO:"):
                out[n] = {"last_price": 200.0, "ohlc": {"close": 190.0}, "oi": 3000, "volume": 5,
                          "timestamp": "2026-10-05 10:59:59",
                          "depth": {"buy": [{"price": 199.5, "quantity": 20}], "sell": [{"price": 200.5, "quantity": 20}]}}
        return out

    async def historical(self, token, interval, start, end, oi=True):
        return [["2026-10-01T00:00:00+0530", 1, 1, 1, 1, 0, 2500]]


def test_sensex_chain_is_built_from_bfo_quotes(monkeypatch):
    """Old code: 'Unknown symbol SENSEX' (no option_root); with one, the BFO rows were never found in the NFO list and
    the options were quoted as NFO:..."""
    monkeypatch.setattr(chain_mod, "datetime", type("D", (datetime,), {"now": staticmethod(lambda tz=None: NOW)}))
    kite = FakeBfoKite()
    data = InsightData(kite, ttl=0)
    chain = asyncio.run(data.option_chain("SENSEX"))
    assert chain["expiry"] == "2026-10-08" and chain["lot_size"] == 20 and chain["strike_step"] == 100.0
    atm = next(r for r in chain["strikes"] if r["strikePrice"] == 81500.0)
    assert atm["CE"]["openInterest"] == 3000 and atm["PE"]["bidprice"] == 199.5
    options = [n for n in kite.asked if n not in ("BSE:SENSEX",)]
    assert options and all(n.startswith("BFO:") for n in options)
    facts = asyncio.run(data.instrument_facts("SENSEX"))
    assert facts["nearest_expiry"] == "2026-10-08" and facts["lot_size"] == 20


def test_t3665_a_sensex_chain_build_holds_its_strikes_as_option_quote_bodies(monkeypatch):
    """T-3665 (T-3737 BSE slice): a BFO chain's strikes were not held in the option-quote store, so every liquidity read of
    a SENSEX / BANKEX contract waited on a /quote call of its own on the 1/s budget; an NSE chain's strikes are held.
    Old code: the read below asked Kite again."""
    monkeypatch.setattr(chain_mod, "datetime", type("D", (datetime,), {"now": staticmethod(lambda tz=None: NOW)}))

    async def no_stream(self, valid):
        return {}
    monkeypatch.setattr(InsightData, "_ws_option_quotes", no_stream)
    kite = FakeBfoKite()
    data = InsightData(kite, ttl=60)

    async def go():
        await data.option_chain("SENSEX")
        asked = len(kite.asked)
        got = await data.option_quotes(["SENSEX26O0881500CE"])
        return asked, got
    asked, got = asyncio.run(go())
    assert got["invalid"] == [] and got["missing"] == [] and "SENSEX26O0881500CE" in got["quotes"]
    assert got["quotes"]["SENSEX26O0881500CE"]["leg"]["bidprice"] == 199.5
    assert len(kite.asked) == asked, "the contract was answered from the chain's own Kite call"


def test_budget_check_fits_every_index_inside_the_kite_target():
    """Old code: no budget check. Nine indices x 2 expiries x 41 strikes x CE/PE in 400-name batches, pass + refresh,
    is 8 /quote calls a minute, inside a quarter of the 0.67/s target (40 a minute)."""
    plan = record_budget.plan(tuple(INDEX_SPOT_NAMES), 0.67, 2.0, 400, 20, index_list=len(INDEX_SPOT_NAMES))
    assert plan.fits and plan.calls_per_minute == 8 and plan.allowed_per_minute == 0.67 * 60 * 0.25
    assert plan.for_minute(NOW) == tuple(INDEX_SPOT_NAMES)
    assert plan.prev_oi_calls_per_day == 9 * 2 * 41 * 2


def test_budget_check_rotates_and_never_drops_an_index():
    """A target too small for the full set rotates: NIFTY and BANKNIFTY every minute, every other index on some minute
    of each rotation, and the plan says it does not fit."""
    symbols = tuple(INDEX_SPOT_NAMES)
    plan = record_budget.plan(symbols, 0.3, 2.0, 400, 20, index_list=9)   # 4.5 calls a minute allowed
    assert not plan.fits and plan.full_calls_per_minute == 8 and plan.calls_per_minute <= plan.allowed_per_minute
    seen = set()
    for m in range(plan.rotation_minutes):
        picked = plan.for_minute(NOW.replace(minute=m))
        assert picked[:2] == ("NIFTY", "BANKNIFTY")
        seen |= set(picked)
    assert seen == set(symbols) and plan.summary()["rotation_minutes"] == plan.rotation_minutes > 1

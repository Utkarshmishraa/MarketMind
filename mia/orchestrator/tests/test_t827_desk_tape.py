"""T-827: the Orchestrator tapes every quote its liquidity gate used (WebSocket or Insight REST), so an off-hours
REPLAY sees what the live gate saw; Insight alone only saw the REST share once T-808 moved most quotes to the
WebSocket. SIMULATED quotes; no network."""
import asyncio
import json
from datetime import datetime

from orchestrator.ideas import liquidity, ws_quotes
from quote_tape import DESK_TAPE_FILE, IST, QuoteTape, TapeReplay

WS = {"tradingsymbol": "NIFTY26OCT23000PE", "source": "KITE_WS_LIVE", "timestamp": "2026-10-16T10:00:01+05:30",
      "lot_size": 65, "leg": {"bidprice": 101.0, "askPrice": 101.5, "lastPrice": 101.2, "totalTradedVolume": 9e5, "openInterest": 4e5}}
REST = {"tradingsymbol": "INFY26OCT1500CE", "source": "KITE_LIVE", "timestamp": "2026-10-16T10:00:00+05:30",
        "lot_size": 400, "leg": {"bidprice": 20.0, "askPrice": 20.4, "lastPrice": 20.2, "totalTradedVolume": 5e4, "openInterest": 3e5}}


def test_prefetch_tapes_websocket_and_rest_quotes_once(tmp_path, monkeypatch):
    monkeypatch.setattr(liquidity, "_TAPE", QuoteTape(tmp_path, DESK_TAPE_FILE))

    async def ws_fetch(contracts, factory=None):
        return {"NIFTY26OCT23000PE": WS}

    async def rest(symbols, factory):
        return {"INFY26OCT1500CE": (REST, None), "BAD26OCT1CE": (None, "not an option contract Kite lists")}
    monkeypatch.setattr(ws_quotes, "fetch", ws_fetch)
    monkeypatch.setattr(liquidity, "_prefetch", rest)
    contracts = [{"tradingsymbol": "NIFTY26OCT23000PE", "instrument_token": 1},
                 {"tradingsymbol": "INFY26OCT1500CE", "instrument_token": 2}, "BAD26OCT1CE"]
    for _ in range(2):   # the same book twice: one tape line per contract
        asyncio.run(liquidity.prefetch_contract_quotes(contracts))
    day = datetime.now(IST).date().isoformat()
    lines = [json.loads(x) for x in (tmp_path / day / DESK_TAPE_FILE).read_text(encoding="utf-8").splitlines()]
    assert sorted(line["q"]["source"] for line in lines) == ["KITE_LIVE", "KITE_WS_LIVE"]
    replay = TapeReplay(tmp_path / day / DESK_TAPE_FILE)
    assert replay.symbols == ["INFY26OCT1500CE", "NIFTY26OCT23000PE"]   # never a contract without a quote


def test_desk_tape_is_off_without_the_variable(monkeypatch):
    monkeypatch.delenv("ORCH_QUOTE_TAPE_DIR", raising=False)
    assert not QuoteTape.from_env("ORCH_QUOTE_TAPE_DIR", DESK_TAPE_FILE).enabled

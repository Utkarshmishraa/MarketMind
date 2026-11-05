"""T-2796: after the close, the next session's likely option contracts are read once into market-data's held day
pieces through the bulk lane, and in session nothing is read. Mocked market-data and Trade Tracker counting every
call; fixed clock on the real session calendar (shared.session); no network, no Kite."""
from __future__ import annotations

from datetime import date, datetime

import httpx

from jobs import warm_option_history as job
from jobs.jobs import load_settings
from shared.session import IST

THU = date(2026, 11, 5)                       # a trading Thursday; the next session is Fri 6 Nov
AFTER_CLOSE = datetime(2026, 11, 5, 16, 30, tzinfo=IST)
IN_SESSION = datetime(2026, 11, 5, 11, 0, tzinfo=IST)


def chain(expiry: str, atm: int, base_token: int) -> dict:
    strikes = []
    for i, k in enumerate(range(atm - 1000, atm + 1001, 50)):
        strikes.append({"strikePrice": k, "CE": {"instrument_token": str(base_token + 2 * i), "tradingsymbol": f"C{k}"},
                        "PE": {"instrument_token": str(base_token + 2 * i + 1), "tradingsymbol": f"P{k}"}})
    return {"atm_strike": atm, "expiry": expiry, "expiry_list": ["2026-11-05", "2026-11-10", "2026-11-17"],
            "strikes": strikes}


def upstream(seen: list):
    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.method, request.url.path, dict(request.url.params), request.headers.get("X-MarketMind-Caller")))
        path = request.url.path
        if path == "/api/trades/personal/positions":
            return httpx.Response(200, json={"items": [
                {"status": "OPEN", "kind": "OPTION", "instrument_token": 777, "tradingsymbol": "HELD"},
                {"status": "OPEN", "kind": "STOCK", "instrument_token": 888},
                {"status": "CLOSED", "kind": "OPTION", "instrument_token": 999}]})
        if path.startswith("/api/market/option-chain/"):
            expiry = request.url.params.get("expiry") or "2026-11-05"   # today's expiry is the chain's default
            return httpx.Response(200, json=chain(expiry, 24550, 1000 if path.endswith("/NIFTY") else 5000))
        if path.startswith("/api/market/historical/"):
            return httpx.Response(200, json={"candles": []})
        return httpx.Response(404)
    return httpx.MockTransport(handler)


def test_after_the_close_it_warms_the_next_sessions_contracts_through_the_bulk_lane():
    seen: list = []
    code, out = job.run(THU, now=AFTER_CLOSE, strikes=2, intervals=("5minute", "15minute"), days=7, max_contracts=60,
                        transport=upstream(seen))
    assert code == 0 and out["next_session"] == "2026-11-06"
    chains = [(p, q) for m, p, q, _ in seen if p.startswith("/api/market/option-chain/")]
    # the chain's own expiry is today's (5 Nov); the next session's nearest expiry (10 Nov) is asked for
    assert ("/api/market/option-chain/NIFTY", {"expiry": "2026-11-10"}) in chains
    history = [(p, q) for m, p, q, _ in seen if p.startswith("/api/market/historical/")]
    # 1 open option position + 2 symbols x 5 strikes x 2 sides = 21 contracts, x 2 intervals
    assert out["contracts"] == 21 and len(history) == 42 and out["positions"] == 1
    assert history[0][0] == "/api/market/historical/777/5minute"           # the open position first
    assert history[0][1] == {"from": "2026-10-29 00:00:00", "to": "2026-11-05 15:40:00"}   # the F&O close (shared.session)
    assert {c for *_, c in seen} == {"jobs"}                               # every call in the bulk lane
    assert all(m == "GET" for m, *_ in seen)                               # read-only


def test_the_cap_keeps_positions_and_the_strikes_nearest_the_money():
    seen: list = []
    code, out = job.run(THU, now=AFTER_CLOSE, strikes=5, intervals=("5minute",), max_contracts=5,
                        transport=upstream(seen))
    history = [p for m, p, q, _ in seen if p.startswith("/api/market/historical/")]
    assert code == 0 and out["contracts"] == 5 and len(history) == 5 and history[0].endswith("/777/5minute")


def test_in_session_nothing_is_read():
    seen: list = []
    code, out = job.run(THU, now=IN_SESSION, transport=upstream(seen))
    assert code == job.OFF_HOURS and seen == []                            # no call at all


def test_the_after_close_chain_runs_it_once_the_bars_are_final():
    j = next(j for j in load_settings().jobs if j.name == "warm_option_history")
    assert j.module == "jobs.warm_option_history" and j.trading_days_only and j.kite_heavy
    assert j.not_before is None and "{session}" in j.args          # it checks the final bars itself

"""T-3418 (owner 12 Nov 2026): the Kite API list's Test button: ONE read-only call through the existing reader of a
switchable row (core/config/kite_api_catalogue.yaml ``test: true``), answered as status, time taken and a short summary
in plain words (counts and dates only: never an account body, a Kite error text or a secret).

GET /api/kite/test/{row_id}, reached only inside the stack (the owner's POST /api/ideas/system/kite-api/test/{row_id};
the web front door does not relay market-data's /api/kite/ paths). A switched-off reader is not called: the answer says
"switched off". Each reader is the one the app uses (its cache included); nothing here orders anything:
  charges        kite_charges.today_report     (today's fills priced by Kite's charges calculation)
  basket_margin  basket_margin.basket_margin   (NIFTY near and next month futures, one lot each: a calendar spread)
  auctions       Kite client GET of the account auctions read (gateway_reads.ACCOUNT_PATHS)
  alerts         Kite client GET of the account alerts read
  continuous     Kite client historical_continuous (the live NIFTY future, the last 30 days)"""
from __future__ import annotations

import time
from datetime import date, datetime, timedelta

from fastapi import Depends, FastAPI, HTTPException

from market_data import basket_margin, kite_charges, kite_switches
from market_data.kite import IST, KiteError
from market_data.order_margin import order_of
from shared.contracts.gateway_reads import ACCOUNT_PATHS
from shared.contracts.kite_api_catalogue import testable_ids
from shared.observability.service_token import require_service_token

ROUTE = "/api/kite/test/{row_id}"
TEST_UNDERLYING = "NIFTY"
CONTINUOUS_DAYS = 30


def nifty_futures(rows: list[dict], today: date) -> list[dict]:
    """The NIFTY NFO futures expiring on or after ``today``, nearest first (Kite instrument list rows)."""
    out = []
    for r in rows:
        if r.get("segment") != "NFO-FUT" or str(r.get("name") or "").upper() != TEST_UNDERLYING:
            continue
        try:
            expiry = date.fromisoformat(str(r.get("expiry"))[:10])
        except ValueError:
            continue
        if expiry >= today:
            out.append({**r, "_expiry": expiry})
    return sorted(out, key=lambda r: r["_expiry"])


def _count(value, word: str) -> str:
    n = len(value) if isinstance(value, list) else 0
    return f"{n} {word}{'' if n == 1 else 's'}"


async def _charges(data) -> str:
    report = await kite_charges.today_report(data.kite)
    return f"{_count(report.get('orders'), 'order')} of today priced by Kite"


async def _basket(data) -> str:
    futures = nifty_futures(await data.kite.instruments("NFO"), datetime.now(IST).date())
    if len(futures) < 2:
        return "no two NIFTY futures listed to price"
    near, far = futures[0], futures[1]
    lot = int(near.get("lot_size") or 0)
    if lot <= 0:
        return "the NIFTY lot size is not in the instrument list"
    legs = [order_of("NFO", near["tradingsymbol"], "BUY", lot, "NRML", None),
            order_of("NFO", far["tradingsymbol"], "SELL", lot, "NRML", None)]
    value = await basket_margin.basket_margin(data.kite, legs, consider_positions=False)
    return (f"NIFTY calendar spread, 1 lot: margin {value['initial']:,.0f} alone, {value['final']:,.0f} as a spread "
            f"(benefit {value['benefit']:,.0f})")


async def _account(data, name: str, word: str) -> str:
    body = await data.kite._get(ACCOUNT_PATHS[name])
    return _count(body, word)


async def _continuous(data) -> str:
    futures = nifty_futures(await data.kite.instruments("NFO"), datetime.now(IST).date())
    if not futures:
        return "no live NIFTY future listed"
    end = datetime.now(IST).replace(tzinfo=None, microsecond=0)
    candles = await data.kite.historical_continuous(futures[0]["instrument_token"], end - timedelta(days=CONTINUOUS_DAYS),
                                                    end)
    days = [str(c[0])[:10] for c in candles if isinstance(c, list) and c]
    span = f", {days[0]} to {days[-1]}" if days else ""
    return f"{_count(candles, 'day candle')}{span}"


READERS = {
    "charges": _charges,
    "basket_margin": _basket,
    "auctions": lambda data: _account(data, "auctions", "auction"),
    "alerts": lambda data: _account(data, "alerts", "alert"),
    "continuous": _continuous,
}


async def run(data, row_id: str, clock=time.perf_counter) -> dict:
    """One test read of ``row_id``: {row_id, status, ms, summary}. status ok | switched_off | a fixed outcome code."""
    if row_id not in READERS or row_id not in testable_ids():
        raise KeyError(row_id)
    if await kite_switches.off(row_id):
        return {"row_id": row_id, "status": "switched_off", "ms": 0, "summary": kite_switches.MESSAGE}
    started = clock()
    try:
        status, summary = "ok", await READERS[row_id](data)
    except KiteError as error:
        status, summary = str(error.status or "ERROR"), "Kite did not answer"
    except (kite_charges.ChargesError, basket_margin.BasketMarginError) as error:
        status, summary = error.code, "Kite did not answer"
    except ValueError:
        status, summary = "INVALID", "the test read could not be built"
    return {"row_id": row_id, "status": status, "ms": round((clock() - started) * 1000), "summary": summary,
            "tested_at": datetime.now(IST).isoformat(timespec="seconds")}


def install(app: FastAPI, data) -> None:
    @app.get(ROUTE, dependencies=[Depends(require_service_token())])   # T-3511: the stack's services only
    async def kite_api_probe(row_id: str):
        """One read-only test call of a switchable Kite reader (status, time taken, a short summary). No order."""
        try:
            return await run(data, row_id)
        except KeyError:
            raise HTTPException(404, "no test for this Kite API") from None

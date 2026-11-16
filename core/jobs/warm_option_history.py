"""T-2796 (perf, 5 Nov: a chart of a new option contract waited 0.9-1.3 s for its first read on the Kite historical
budget): after the close, warm the next session's likely option contracts into market-data's held day pieces
(market_data/history_days.py), so the morning's first chart read of them is served from the cache.

    python -m jobs.warm_option_history --session <YYYY-MM-DD> [--symbols NIFTY,BANKNIFTY] [--strikes 5]
        [--intervals 5minute,15minute] [--days 7] [--max-contracts 60]

Contracts: per symbol, the at-the-money strike +- ``--strikes`` steps of the expiry nearest the NEXT session
(market-data's option chain of that expiry: GET /api/market/option-chain/{symbol}?expiry=), calls and puts, plus every
OPEN option position of the Trade Tracker (GET /api/trades/personal/positions). Each contract x interval is one
GET /api/market/historical/{token}/{interval} of the last ``--days`` calendar days to the close, tagged
X-MarketMind-Caller: jobs, the bulk lane of config/kite_limits.yaml (market-data's one Kite budget spaces the calls; a
held day is not asked of Kite again). At most ``--max-contracts`` contracts (positions first).

Time rule (shared.session, the one session owner): it runs only once the session's bars are final
(``settled_since``: after the F&O close, before the next pre-open). In session, or on a day the calendar cannot say,
it reads nothing (run: OFF_HOURS 5; the process reports DEFERRED and exits 0). Exit: 0 = done; DOWN (3) =
market-data not reachable; 1 = any other failure.
Read-only: never an order, never a Kite login."""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date, datetime, timedelta

import httpx

import shared.session
from shared.contracts import market_data_client
from shared.session import IST
from shared.contracts import trades_client   # T-2838: the one trades URL rule

DOWN = 3
OFF_HOURS = 5
CALLER = "jobs"   # config/kite_limits.yaml lanes.bulk
TS = "%Y-%m-%d %H:%M:%S"


def next_expiry(expiries: list[str], after: date) -> str | None:
    """The nearest listed expiry on or after ``after`` (the next session), as YYYY-MM-DD; None when none is listed."""
    days = sorted(e for e in expiries or [] if isinstance(e, str) and e >= after.isoformat())
    return days[0] if days else None


def chain_contracts(chain: dict, strikes_each_side: int) -> list[dict]:
    """The calls and puts of the at-the-money strike +- ``strikes_each_side`` listed strikes of one chain answer
    (nearest the ATM first). Rows without an instrument token are left out."""
    atm = chain.get("atm_strike")
    rows = [r for r in chain.get("strikes") or [] if isinstance(r, dict) and isinstance(r.get("strikePrice"), (int, float))]
    if not isinstance(atm, (int, float)) or not rows:
        return []
    rows.sort(key=lambda r: float(r["strikePrice"]))
    centre = min(range(len(rows)), key=lambda i: abs(float(rows[i]["strikePrice"]) - float(atm)))
    picked = rows[max(0, centre - strikes_each_side): centre + strikes_each_side + 1]
    picked.sort(key=lambda r: abs(float(r["strikePrice"]) - float(atm)))
    out = []
    for row in picked:
        for side in ("CE", "PE"):
            leg = row.get(side) or {}
            token = leg.get("instrument_token")
            if token not in (None, ""):
                out.append({"token": int(token), "tradingsymbol": leg.get("tradingsymbol"), "source": "INDEX_ATM"})
    return out


def position_contracts(body: dict | None) -> list[dict]:
    """The OPEN option positions of the Trade Tracker's positions answer, with their instrument token."""
    out = []
    for item in (body or {}).get("items") or []:
        if isinstance(item, dict) and item.get("status") == "OPEN" and item.get("kind") == "OPTION" \
                and item.get("instrument_token") not in (None, ""):
            out.append({"token": int(item["instrument_token"]), "tradingsymbol": item.get("tradingsymbol"),
                        "source": "OPEN_POSITION"})
    return out


def run(session: date, *, now: datetime | None = None, symbols: tuple[str, ...] = ("NIFTY", "BANKNIFTY"),
        strikes: int = 5, intervals: tuple[str, ...] = ("5minute", "15minute"), days: int = 7, max_contracts: int = 60,
        transport: httpx.BaseTransport | None = None, schedule=None, timeout: float = 60.0) -> tuple[int, dict]:
    now = now or datetime.now(IST)
    sched = schedule or shared.session.load()
    if shared.session.settled_since(now, sched) is None:
        return OFF_HOURS, {"status": "OFF_HOURS", "detail": "the session's bars are not final (in session, settling, "
                                                            "or the calendar cannot say): nothing read"}
    close = shared.session.quiet_since(now, sched)
    following = shared.session.next_session(close.date(), schedule=sched)
    base = market_data_client.base_url()
    tracker = trades_client.base_url()
    headers = {"X-MarketMind-Caller": CALLER}
    notes: list[str] = []
    contracts: list[dict] = []
    try:
        with httpx.Client(transport=transport, timeout=httpx.Timeout(timeout, connect=5.0), headers=headers) as client:
            try:
                positions = client.get(f"{tracker}/api/trades/personal/positions", params={"status": "open"})
                positions.raise_for_status()
                contracts += position_contracts(positions.json())
            except (httpx.HTTPError, ValueError) as exc:   # the index contracts are still warmed; said in the result
                notes.append(f"open positions not read ({type(exc).__name__})")
            for symbol in symbols:
                first = client.get(f"{base}/api/market/option-chain/{symbol}")
                first.raise_for_status()
                chain = first.json()
                expiry = next_expiry(chain.get("expiry_list") or [], following)
                if expiry is None:
                    notes.append(f"{symbol}: no expiry on or after {following.isoformat()}")
                    continue
                if expiry != chain.get("expiry"):
                    answer = client.get(f"{base}/api/market/option-chain/{symbol}", params={"expiry": expiry})
                    answer.raise_for_status()
                    chain = answer.json()
                contracts += chain_contracts(chain, strikes)
            picked: list[dict] = []
            for contract in contracts:   # positions first, then each symbol's strikes nearest the money
                if len(picked) < max_contracts and all(c["token"] != contract["token"] for c in picked):
                    picked.append(contract)
            start = (close - timedelta(days=days)).replace(hour=0, minute=0, second=0, microsecond=0)
            params = {"from": start.strftime(TS), "to": close.strftime(TS)}
            warmed = failed = 0
            for contract in picked:
                for interval in intervals:
                    reply = client.get(market_data_client.historical_url(contract["token"], interval), params=params)
                    if reply.status_code == 200:
                        warmed += 1
                    else:
                        failed += 1
    except (httpx.ConnectError, httpx.ConnectTimeout):
        return DOWN, {"status": "DOWN"}
    except (httpx.HTTPError, ValueError) as exc:
        return 1, {"status": "FAILED", "reason": type(exc).__name__}
    out = {"status": "DONE", "session": session.isoformat(), "next_session": following.isoformat(),
           "contracts": len(picked), "reads": warmed, "failed": failed, "notes": notes,
           "positions": sum(1 for c in picked if c["source"] == "OPEN_POSITION")}
    return (0 if not failed else 1), out


def main() -> int:  # pragma: no cover - process entry; run() carries the logic
    parser = argparse.ArgumentParser(prog="jobs.warm_option_history")
    parser.add_argument("--session", required=True)
    parser.add_argument("--symbols", default="NIFTY,BANKNIFTY")
    parser.add_argument("--strikes", type=int, default=5)
    parser.add_argument("--intervals", default="5minute,15minute")
    parser.add_argument("--days", type=int, default=7)
    parser.add_argument("--max-contracts", type=int, default=60)
    args = parser.parse_args()
    code, out = run(date.fromisoformat(args.session), symbols=tuple(s for s in args.symbols.split(",") if s),
                    strikes=args.strikes, intervals=tuple(i for i in args.intervals.split(",") if i), days=args.days,
                    max_contracts=args.max_contracts)
    print(json.dumps(out), flush=True)
    from shared.contracts.batch_result import report
    if code == OFF_HOURS:   # not final, not an incident: the chain tries again after the close
        report(0, deferred=True, detail=out["detail"])
        return 0
    if code == 0:
        report(out.get("reads", 0), expected=None, detail=f"{out.get('contracts', 0)} contracts warmed for "
               f"{out.get('next_session')}: {'; '.join(out.get('notes') or []) or 'all read'}")
    return code


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())

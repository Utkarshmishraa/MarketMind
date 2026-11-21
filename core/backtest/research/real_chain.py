"""T-4333 (owner 21 Nov 2026: "run it against the only data we hold with real option-chain / price detail ... real recorded prices, not model
prices"): the recorded option chain as one reader, and a trade priced on it. RESEARCH, READ ONLY on a copy of the data root.

What we hold with real intraday option detail (inventory 21 Nov 2026): ``backtest/options_minute/<contract>.json.gz``, 1-minute bars of 2,518
real contracts (Oct, Nov and Dec 2026 expiries; Kite history, with the contract's own lot, expiry and strike) and ``live_sessions/<day>/
option_quotes.ndjson.gz`` (recorded bid and ask of the option universe). The NSE end-of-day chains (``fo_eod``) give daily closes only. A trade
here enters and exits at a RECORDED bar price (the bar's open at the entry minute, ask side by the measured half-spread; the exit on the bid
side), never a Black-Scholes premium, and pays the dated charges (``option_charges``). Where the contract was not recorded the trade is
``no real bars``, never a model price.

The plan arithmetic (stop, target ladder, booking, stop to cost, time exit, fills through the bid, the T-053 ambiguous-bar rule, charges) is
``channel_plan.plan_trade``, the one place it lives; this module only supplies the REAL path and the contract's facts.
"""
from __future__ import annotations

import gzip
import json
from datetime import date, datetime
from pathlib import Path

from backtest.research import channel_plan as cp
from backtest.research import channel_rules as cr
from shared.contracts.kite_names import format_strike
from shared.session import IST

LABEL = ("REAL_OPTION: our recorded 1-minute option bars (Oct to Dec 2026 expiries, 26 recorded sessions, 15 Oct to 19 Nov 2026) and the "
         "measured half-spread; charges from the dated schedule. Small n: a check against the model, not a verdict.")
TICK = 0.05           # the option tick of every recorded contract (Kite: 0.05)
FIRST_SESSION = date(2026, 10, 15)


def contract_names(underlying: str, expiry: date, strike: float, side: str) -> list[str]:
    """The Kite tradingsymbols a contract can carry: the weekly form (yy, one month character, dd) and the monthly form."""
    k = format_strike(strike)
    mc = {10: "O", 11: "N", 12: "D"}.get(expiry.month, str(expiry.month))
    return [f"{underlying}{expiry:%y}{mc}{expiry:%d}{k}{side}", f"{underlying}{expiry:%y}{expiry:%b}".upper() + f"{k}{side}"]


def folder(data_root: str | Path) -> Path:
    return Path(data_root) / "backtest" / "options_minute"


def read_contract(data_root: str | Path, name: str) -> dict | None:
    """{name, lot, expiry, strike, side, underlying, t, o, h, l, c, v} of one recorded contract (epoch seconds), None when not recorded."""
    f = folder(data_root) / f"{name}.json.gz"
    if not f.is_file():
        return None
    try:
        doc = json.loads(gzip.open(f, "rt", encoding="utf-8").read())
    except (OSError, ValueError, EOFError):
        return None
    t, o, h, l, c, v = [], [], [], [], [], []
    for r in doc.get("candles") or []:
        s = str(r[0])
        t.append(datetime.fromisoformat(s[:-2] + ":" + s[-2:]).timestamp())
        o.append(float(r[1])); h.append(float(r[2])); l.append(float(r[3])); c.append(float(r[4])); v.append(float(r[5] or 0))
    if len(o) < 3:
        return None
    return {"name": name, "lot": int(doc.get("lot_size") or 0), "expiry": doc.get("expiry"), "strike": doc.get("strike"),
            "side": doc.get("option_type"), "underlying": doc.get("underlying"), "t": t, "o": o, "h": h, "l": l, "c": c, "v": v}


def find_contract(data_root: str | Path, underlying: str, expiry: date, strike: float, side: str) -> dict | None:
    for name in contract_names(underlying, expiry, strike, side):
        got = read_contract(data_root, name)
        if got is not None:
            return got
    return None


def index_of(data_root: str | Path) -> list[dict]:
    """One row per recorded contract from its file name and header (underlying, expiry, strike, side, lot, first and last bar day). Reads each
    file once; the caller keeps the result."""
    rows = []
    for f in sorted(folder(data_root).glob("*.json.gz")):
        try:
            doc = json.loads(gzip.open(f, "rt", encoding="utf-8").read())
        except (OSError, ValueError, EOFError):
            continue
        cand = doc.get("candles") or []
        if not cand:
            continue
        rows.append({"name": f.name[:-8], "underlying": doc.get("underlying"), "expiry": doc.get("expiry"), "strike": doc.get("strike"),
                     "side": doc.get("option_type"), "lot": doc.get("lot_size"), "first": str(cand[0][0])[:10], "last": str(cand[-1][0])[:10]})
    return rows


def start_index(contract: dict, entry_epoch: float, max_wait_s: float = 300.0) -> int | None:
    """The first bar opening at or after ``entry_epoch`` within ``max_wait_s`` (a contract that did not trade that minute: the next bar, never
    a later one); None when there is none."""
    from bisect import bisect_left
    i = bisect_left(contract["t"], entry_epoch)
    if i >= len(contract["t"]) or contract["t"][i] - entry_epoch > max_wait_s:
        return None
    return i


def costs_on(session: date) -> dict:
    from option_charges import backtest_costs, load_costs, schedule_for
    return schedule_for(backtest_costs(load_costs()), session)[0]


def half_spread(underlying: str, premium: float, at: datetime, spot_moneyness: str = "ATM+-1%") -> float | None:
    from backtest.research import execution as ex
    from option_charges import friction_for
    cell = friction_for(underlying, premium, at, spot_moneyness)
    return None if cell is None else ex.half_spread(cell, ex.MODELS["base"])


def moneyness_band(strike: float, spot: float | None, side: str) -> str:
    """The friction table's band of a strike against the spot (ATM+-1% when the spot is unknown)."""
    if not spot:
        return "ATM+-1%"
    otm = (strike - spot) / spot * 100 * (1 if side == "CE" else -1)
    return "ITM>1%" if otm < -1 else "ATM+-1%" if otm <= 1 else "OTM1-3%" if otm <= 3 else "OTM3-7%" if otm <= 7 else "OTM>7%"


def measured_halves(data_root: str | Path, session: date) -> dict[str, float]:
    """{tradingsymbol: median half-spread (ask - bid) / (2 x mid)} over the session's recorded quotes with a two-sided book (the REAL spread
    the market held that day); empty when the day has no recorded quotes."""
    import statistics
    f = Path(data_root) / "live_sessions" / session.isoformat() / "option_quotes.ndjson.gz"
    if not f.is_file():
        return {}
    seen: dict[str, list[float]] = {}
    with gzip.open(f, "rt", encoding="utf-8") as fh:
        for line in fh:
            try:
                leg = (json.loads(line).get("q") or {}).get("leg") or {}
            except ValueError:
                continue
            b, a, sym = leg.get("bidprice"), leg.get("askPrice"), leg.get("tradingsymbol")
            if sym and b and a and a >= b > 0:
                seen.setdefault(sym, []).append((a - b) / (a + b))
    return {k: statistics.median(v) for k, v in seen.items() if len(v) >= 5}


def trade_on(contract: dict, entry_epoch: float, plan: cp.Plan, *, spot: float | None = None, exit_epoch: float | None = None,
             half: float | None = None) -> dict | None:
    """``plan`` run on the contract's recorded bars from ``entry_epoch``. The row of ``plan_trade`` plus ``entry_mid`` (the bar's open) and
    ``half_spread`` (``half`` when given, the measured half-spread of that contract that day, else the friction table's cell); None when the
    contract has no bar in time or neither source has a spread."""
    i = start_index(contract, entry_epoch)
    if i is None or contract["o"][i] <= 0:
        return None
    at = datetime.fromtimestamp(contract["t"][i], tz=IST)
    if half is None:
        half = half_spread(contract["underlying"], contract["o"][i], at, moneyness_band(float(contract["strike"]), spot, contract["side"]))
    if half is None:
        return None
    sess = at.date()
    path = {k: contract[k] for k in ("o", "h", "l", "c", "t")}
    costs = costs_on(sess)
    res = cp.plan_trade(path, i, plan, half_spread=half, tick=TICK, lot=float(contract["lot"]), costs=costs,
                        symbol=contract["name"], exit_epoch=exit_epoch)
    return {**res, "entry_mid": contract["o"][i], "half_spread": round(half, 5), "session": sess.isoformat(), "plan": plan.name}


def exit_epoch(rule: str, entry_epoch: float, session: date, next_session: date | None) -> float:
    return cp.exit_epoch_for(rule, entry_epoch, session, next_session)


def next_session_of(contract: dict, session: date) -> date | None:
    """The next session the contract has bars on (the recorded calendar is the only one this module knows)."""
    days = sorted({datetime.fromtimestamp(t, tz=IST).date() for t in contract["t"]})
    later = [d for d in days if d > session]
    return later[0] if later else None


def day_start(session: date) -> float:
    return cr.day_epoch(session)

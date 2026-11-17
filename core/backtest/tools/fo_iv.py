"""T-3449: implied volatility of every real NSE option close in the F&O end-of-day store (backtest.tools.fo_bhavcopy),
with its smile by log-moneyness and the term structure per date. DERIVED from REAL_PRICES, labelled; research only.

Model: Black-76 (``option_facts.black76_implied_vol``, the one solver) on the option's close, priced off the FORWARD
of its own expiry:

- FUTURE: the same-symbol, same-expiry future's close (index and stock options alike; NSE lists monthly futures);
- PARITY: no future of that expiry (weekly index expiries): F = K + e^(rT) (C - P) at the liquid strike where the call
  and the put are closest in price (put-call parity on European options, which NSE index and stock options are);
- none: no IV (flag NO_FORWARD), never a spot guess.

Time: calendar days from the trade date's close to the expiry's close / 365 (15:30 to 15:30). Rate: the one configured
risk-free rate (``market_rates.risk_free_rate``), one rate for all history like the MODELLED layer (an approximation:
rates were higher in 2016-19; in Black-76 the rate only discounts, so the IV moves by well under a vol point).

Flags (a flagged row keeps its IV for audit but never enters a smile or the term structure):
NO_TRADES (zero contracts: the close is carried, stale), THIN (fewer than ``min_contracts``), TICK_FLOOR (a close at or
below ``TICK``), EXPIRY_DAY (no time left), NO_FORWARD, NO_IV (no volatility in the solver band explains the price,
e.g. below the discounted intrinsic value).

Smile: per (date, symbol, expiry), the liquid OUT-of-the-money side only (calls at k = ln(K/F) >= 0, puts below), as
(k, iv) points. ``smile_iv`` interpolates linearly between liquid strikes and returns None outside the liquid range:
never extrapolated. Term structure: per (date, symbol), each expiry's at-the-money IV (the smile at k = 0, so None when
the liquid strikes do not straddle the forward), with days to expiry and the forward basis.

    python -m backtest.tools.fo_iv [--db <store>] [--from YYYY-MM-DD] [--to YYYY-MM-DD] [--redo]
"""
from __future__ import annotations

import argparse
import json
import math
from collections import defaultdict
from datetime import date
from pathlib import Path

from shared.contracts.option_facts import black76_implied_vol, parity_forward

TICK = 0.05             # NSE option tick (Rs), the price floor of a traded option
MIN_CONTRACTS = 10      # UNCALIBRATED house value: fewer contracts in a day = THIN, kept out of the smile
LABEL = "REAL_PRICES (NSE F&O bhavcopy closes); IV DERIVED by Black-76 off the same-expiry forward"
FUTURE, PARITY = "FUTURE", "PARITY"
FLAGS = ("NO_TRADES", "THIN", "TICK_FLOOR", "EXPIRY_DAY", "NO_FORWARD", "NO_IV")
IV_SCHEMA = """
CREATE TABLE IF NOT EXISTS fo_iv (
    trade_date TEXT NOT NULL, symbol TEXT NOT NULL, expiry TEXT NOT NULL, strike REAL NOT NULL, option_type TEXT NOT NULL,
    price REAL, contracts INTEGER, forward REAL, forward_basis TEXT, years REAL, log_moneyness REAL, iv REAL,
    flags TEXT NOT NULL, PRIMARY KEY (trade_date, symbol, expiry, strike, option_type)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS fo_term (
    trade_date TEXT NOT NULL, symbol TEXT NOT NULL, expiry TEXT NOT NULL, days INTEGER NOT NULL, forward REAL,
    forward_basis TEXT, atm_iv REAL, k_min REAL, k_max REAL, points INTEGER NOT NULL,
    PRIMARY KEY (trade_date, symbol, expiry)) WITHOUT ROWID;
"""


def years_to(trade_date: str, expiry: str) -> float:
    return (date.fromisoformat(expiry) - date.fromisoformat(trade_date)).days / 365.0


def _liquid(row: dict, min_contracts: int) -> bool:
    return (row.get("contracts") or 0) >= min_contracts and (row.get("close") or 0) > TICK


def forwards(rows: list[dict], rate: float, min_contracts: int = MIN_CONTRACTS) -> dict[tuple[str, str], tuple[float, str]]:
    """{(symbol, expiry): (forward, FUTURE | PARITY)} of one trade date's rows."""
    out: dict[tuple[str, str], tuple[float, str]] = {}
    for r in rows:
        if r["instrument"].startswith("FUT"):
            price = r["close"] if (r.get("contracts") or 0) > 0 and r.get("close") else (r.get("settle") or r.get("close"))
            if price and price > 0:
                out[(r["symbol"], r["expiry"])] = (float(price), FUTURE)
    legs: dict[tuple[str, str, float], dict[str, dict]] = defaultdict(dict)
    for r in rows:
        if r["instrument"].startswith("OPT") and (r["symbol"], r["expiry"]) not in out and _liquid(r, min_contracts):
            legs[(r["symbol"], r["expiry"], r["strike"])][r["option_type"]] = r
    pairs: dict[tuple[str, str], list[tuple[float, float, float]]] = defaultdict(list)
    day: dict[tuple[str, str], str] = {}
    for (symbol, expiry, strike), pair in legs.items():
        if "CE" in pair and "PE" in pair:
            pairs[(symbol, expiry)].append((strike, pair["CE"]["close"], pair["PE"]["close"]))
            day[(symbol, expiry)] = pair["CE"]["trade_date"]
    for key, rows in pairs.items():
        # the one parity forward (T-3785), at the single pair whose closes are closest (non-simultaneous closes)
        par = parity_forward(rows, years_to(day[key], key[1]), rate, strikes=1)
        if par is not None:
            out[key] = (par["forward"], PARITY)
    return out


def row_iv(row: dict, forward: tuple[float, str] | None, rate: float, min_contracts: int = MIN_CONTRACTS) -> dict:
    """One option row's IV point with its flags."""
    flags = []
    contracts, price = int(row.get("contracts") or 0), row.get("close")
    if contracts == 0:
        flags.append("NO_TRADES")
    elif contracts < min_contracts:
        flags.append("THIN")
    if price is None or price <= TICK:
        flags.append("TICK_FLOOR")
    years = years_to(row["trade_date"], row["expiry"])
    if years <= 0:
        flags.append("EXPIRY_DAY")
    if forward is None:
        flags.append("NO_FORWARD")
    fwd, basis = forward or (None, None)
    iv = None
    if fwd and years > 0 and price and price > 0:
        iv = black76_implied_vol(float(price), fwd, float(row["strike"]), years, rate, row["option_type"])
        if iv is None:
            flags.append("NO_IV")
    return {"trade_date": row["trade_date"], "symbol": row["symbol"], "expiry": row["expiry"], "strike": row["strike"],
            "option_type": row["option_type"], "price": price, "contracts": contracts, "forward": fwd,
            "forward_basis": basis, "years": round(years, 6),
            "log_moneyness": round(math.log(row["strike"] / fwd), 6) if fwd and row["strike"] > 0 else None,
            "iv": round(iv, 6) if iv is not None else None, "flags": flags}


def smile_points(points: list[dict]) -> list[tuple[float, float]]:
    """(k, iv) of one expiry's clean out-of-the-money points, sorted by k."""
    out = [(p["log_moneyness"], p["iv"]) for p in points
           if not p["flags"] and p["iv"] is not None and p["log_moneyness"] is not None
           and ((p["option_type"] == "CE") == (p["log_moneyness"] >= 0))]
    return sorted(out)


def smile_iv(points: list[tuple[float, float]], k: float) -> float | None:
    """The smile at log-moneyness ``k``: linear between the two liquid strikes around it; None outside the liquid range
    (never extrapolated) or with no point."""
    if not points or k < points[0][0] or k > points[-1][0]:
        return None
    for (k0, v0), (k1, v1) in zip(points, points[1:]):
        if k0 <= k <= k1:
            return v0 if k1 == k0 else v0 + (v1 - v0) * (k - k0) / (k1 - k0)
    return points[0][1]   # a single point exactly at k


def surface(rows: list[dict], rate: float, min_contracts: int = MIN_CONTRACTS) -> dict:
    """One trade date: {"points": every option row's IV point, "smiles": {(symbol, expiry): [(k, iv)]},
    "term": {symbol: [{expiry, days, forward, forward_basis, atm_iv, k_min, k_max, points}]}, "label"}."""
    fwd = forwards(rows, rate, min_contracts)
    points = [row_iv(r, fwd.get((r["symbol"], r["expiry"])), rate, min_contracts)
              for r in rows if r["instrument"].startswith("OPT")]
    by_expiry: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for p in points:
        by_expiry[(p["symbol"], p["expiry"])].append(p)
    smiles = {key: smile_points(ps) for key, ps in sorted(by_expiry.items())}
    term: dict[str, list[dict]] = defaultdict(list)
    for (symbol, expiry), smile in smiles.items():
        first = by_expiry[(symbol, expiry)][0]
        forward, basis = fwd.get((symbol, expiry), (None, None))
        atm = smile_iv(smile, 0.0)
        term[symbol].append({"expiry": expiry, "days": (date.fromisoformat(expiry) - date.fromisoformat(first["trade_date"])).days,
                             "forward": forward, "forward_basis": basis,
                             "atm_iv": round(atm, 6) if atm is not None else None,
                             "k_min": smile[0][0] if smile else None, "k_max": smile[-1][0] if smile else None,
                             "points": len(smile)})
    return {"points": points, "smiles": smiles, "term": dict(term), "label": LABEL}


def write(store, trade_date: str, result: dict) -> int:
    """The date's IV points and term structure into the store (replacing that date). A NO_TRADES point (a carried,
    stale close) is not stored: its IV says nothing, and it is most of the rows."""
    kept = [p for p in result["points"] if "NO_TRADES" not in p["flags"]]
    with store.connect() as conn:
        conn.executescript(IV_SCHEMA)
        conn.execute("DELETE FROM fo_iv WHERE trade_date = ?", (trade_date,))
        conn.execute("DELETE FROM fo_term WHERE trade_date = ?", (trade_date,))
        conn.executemany("INSERT INTO fo_iv VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                         [(p["trade_date"], p["symbol"], p["expiry"], p["strike"], p["option_type"], p["price"],
                           p["contracts"], p["forward"], p["forward_basis"], p["years"], p["log_moneyness"], p["iv"],
                           ",".join(p["flags"])) for p in kept])
        conn.executemany("INSERT INTO fo_term VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                         [(trade_date, symbol, t["expiry"], t["days"], t["forward"], t["forward_basis"], t["atm_iv"],
                           t["k_min"], t["k_max"], t["points"]) for symbol, ts in result["term"].items() for t in ts])
    return len(kept)


def done_dates(store) -> set[str]:
    with store.connect() as conn:
        conn.executescript(IV_SCHEMA)
        return {r[0] for r in conn.execute("SELECT DISTINCT trade_date FROM fo_term")}


def main(argv: list[str] | None = None) -> int:
    import market_rates
    from backtest.tools.fo_bhavcopy import Store, default_paths
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--db", default=None)
    parser.add_argument("--from", dest="first", default=None)
    parser.add_argument("--to", dest="last", default=None)
    parser.add_argument("--redo", action="store_true", help="recompute dates already done")
    parser.add_argument("--min-contracts", type=int, default=MIN_CONTRACTS)
    args = parser.parse_args(argv)
    store = Store(Path(args.db) if args.db else default_paths()[1])
    rate = market_rates.risk_free_rate()
    done = set() if args.redo else done_dates(store)
    dates = [d for d in store.dates(args.first, args.last) if d not in done]
    points = sum(write(store, d, surface(store.day(d), rate, args.min_contracts)) for d in dates)
    print(json.dumps({"dates": len(dates), "points": points, "rate": rate, "label": LABEL}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

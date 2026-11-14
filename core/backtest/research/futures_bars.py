"""T-3454: a research row on DAY candles charged as a futures round trip (``costs: futures``) is priced on the dated futures contract's own
NSE day bars (the T-3449 F&O end-of-day store, ``fo_bhavcopy.Store.future_bars``: every contract's OHLC from NSE's daily F&O bhavcopy,
loaded from 2018), not on the cash / index bars its detector reads. Label ``FUTURES_DAILY_BARS``; an intraday row stays the labelled cash
proxy (``futures_proxy``: no intraday futures history is held).

The detector still decides on the cash bars (signal, entry session, exit session, the point of each bar it fills at). Each closed trade is
then priced on the FRONT-MONTH contract of its entry session (the nearest NSE expiry on or after it, from the store's own contracts) and
rolled at that contract's expiry the one way ``dated_futures.price_trade`` rolls (its last bar's close, the next contract at the next
session's open). The fill on a contract bar is the SAME POINT of the day as the cash fill (``same_point``): the cash bar's open / close /
high / low gives the contract's own; a level inside the bar (a stop or target touched) is placed at the same fraction of the contract's
low-high range. Costs: each leg one futures round trip through the one charges formula (``option_charges.tariff_round_trip``, costs.yaml
``futures`` of the leg's entry date) on the leg's own futures prices, on ``fee_pct``'s notional.

No look-ahead, development only: contract bars are read before the holdout start (cut in the query) and only on development sessions, so a
trade whose hold leaves the development span has no bar and is excluded. Excluded trades (``dated_futures`` reasons: no contract bar, a roll
gap, an NSE split / bonus adjustment inside the hold, ``config/fo_adjustment_days.json``) are counted, never priced from the cash bars.
"""
from __future__ import annotations

from datetime import date

FUTURES_DAILY = "FUTURES_DAILY_BARS"
LABEL = ("dated front-month futures day bars (NSE F&O bhavcopy, fo_eod store): the cash signal's entry and exit at the same point of the "
         "contract's own day bar, rolled at expiry (last close -> next open), each leg one futures round trip (tariff_round_trip)")
EPS = 1e-9
# T-3454: the pricing's meaning, in the development cache key of every day futures row (a change reprices them once)
PRICING_VERSION = "futures_daily/1"


def same_point(cash_bar, bar, price: float | None) -> float | None:
    """The contract's price at the point of its day bar where ``price`` sits on the cash bar: open / close / high / low map to the contract's
    own; a level inside the cash range to the same fraction of the contract's range (clipped into it). None without a cash bar or price."""
    if cash_bar is None or price is None:
        return None
    p = float(price)
    for field in ("open", "close", "high", "low"):
        if abs(p - float(getattr(cash_bar, field))) <= EPS * max(1.0, abs(p)):
            return float(getattr(bar, field))
    lo, hi = float(cash_bar.low), float(cash_bar.high)
    if hi - lo <= EPS:
        return float(bar.close)
    frac = min(max((p - lo) / (hi - lo), 0.0), 1.0)
    return float(bar.low) + frac * (float(bar.high) - float(bar.low))


def book(contracts: dict, development: set[str], actions: list[date]) -> dict:
    """``dated_futures``' book from the store's contracts, cut to development sessions."""
    kept = {e: {d: b for d, b in bars.items() if d.isoformat() in development} for e, bars in contracts.items()}
    kept = {e: bars for e, bars in kept.items() if bars}
    sessions = sorted({d for bars in kept.values() for d in bars})
    return {"contracts": kept, "expiries": sorted(kept), "sessions": sessions, "actions": sorted(actions), "label": FUTURES_DAILY}


def leg_cost(costs: dict):
    """One leg's futures round trip in % of its entry value: ``tariff_round_trip`` on the leg's prices (None: a rate is missing)."""
    from option_charges import schedule_for, tariff_round_trip
    from backtest.tools.tomorrow_watchlist_stretch_study import NOTIONAL_RUPEES

    def one(leg: dict, side: int) -> float | None:
        rates = (schedule_for(dict(costs), date.fromisoformat(leg["entry_day"]))[0] or {}).get("futures")
        qty = NOTIONAL_RUPEES / leg["entry"]
        got = tariff_round_trip(leg["entry"], leg["exit"], qty, "BUY" if side > 0 else "SELL", rates, "futures")
        return None if got is None else got["total"] / NOTIONAL_RUPEES * 100.0
    return one


def price(ev: dict, fbook: dict, cash: dict, costs: dict) -> dict:
    """One closed event priced on the dated contracts (``dated_futures.price_trade``), or ``excluded`` with its reason."""
    from backtest.core import dated_futures
    if not ev.get("entry_day") or not ev.get("exit_day"):
        return dated_futures.price_trade(ev, fbook, costs, label=FUTURES_DAILY)   # NO_EXIT_DAY
    d0, d1 = date.fromisoformat(ev["entry_day"]), date.fromisoformat(ev["exit_day"])
    got = dated_futures.price_trade(ev, fbook, costs, label=FUTURES_DAILY, leg_cost=leg_cost(costs),
                                    entry_at=lambda bar: same_point(cash.get(d0), bar, ev.get("entry_price")),
                                    exit_at=lambda bar: same_point(cash.get(d1), bar, ev.get("exit_price")))
    if not got.get("excluded"):
        got["futures_cost_pct"] = got.pop("cost_pct")
        for k in ("net_pct", "traded_cost_pct"):
            got.pop(k, None)
    return got


def reprice(events: list[dict], data, symbol: str, store_name: str, costs: dict) -> tuple[list[dict], dict]:
    """(events, counts): every closed event of ``symbol`` priced on its dated futures day bars; an open one unchanged. No store: the events
    unchanged and the counts say so (the row then stays the labelled cash proxy)."""
    from backtest.core import nse_adjustments
    try:
        store = data._fo_store()
    except FileNotFoundError as exc:
        return events, {"basis": None, "why": str(exc)}
    record = nse_adjustments.load()
    actions = [date.fromisoformat(r["day"]) for r in (record.get("days") or {}).get(store_name, []) if r.get("day")]
    fbook = book(store.future_bars(store_name, data.holdout_from), data.development, actions)
    cash = {b.session: b for b in data.daily(symbol) if b.session.isoformat() in data.development}
    out, counts = [], {"basis": FUTURES_DAILY, "priced": 0, "rolled": 0, "excluded": {}}
    for ev in events:
        if ev.get("gross_pct") is None:
            out.append(ev)
            continue
        got = price(ev, fbook, cash, costs)
        if got.get("excluded"):
            counts["excluded"][got["excluded"]] = counts["excluded"].get(got["excluded"], 0) + 1
        else:
            counts["priced"] += 1
            counts["rolled"] += bool(got.get("rolls"))
        out.append(got)
    return out, counts


def merge(into: dict | None, part: dict | None) -> dict | None:
    """Sum two symbols' counts (the row's development figure)."""
    if part is None:
        return into
    if into is None:
        return {**part, "excluded": dict(part.get("excluded") or {})}
    if into.get("basis") is None or part.get("basis") is None:
        return into
    into["priced"] += part["priced"]
    into["rolled"] += part["rolled"]
    for k, v in part["excluded"].items():
        into["excluded"][k] = into["excluded"].get(k, 0) + v
    return into


def summary(counts: dict | None) -> dict | None:
    """The row's ``development.futures_basis``: label, priced and excluded trades; no store: the cash proxy label with why."""
    if counts is None:
        return None
    if counts.get("basis") is None:
        from backtest.research.futures_proxy import FUTURES_PROXY, LABEL as PROXY
        return {"basis": FUTURES_PROXY, "label": PROXY, "why": counts.get("why")}
    return {"basis": FUTURES_DAILY, "label": LABEL, "priced": counts["priced"], "rolled": counts["rolled"],
            "excluded_by_reason": dict(sorted(counts["excluded"].items())), "pricing": PRICING_VERSION,
            "source": "NSE F&O bhavcopy day bars (fo_eod store), development sessions only, before the holdout start"}

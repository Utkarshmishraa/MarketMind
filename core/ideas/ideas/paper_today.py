"""T-3068 (owner 6 Nov 2026: "our system is doing paper trading in real time, why am I not seeing them anywhere?"): the
session's paper trades as one light read, GET /api/ideas/paper-today, for the top card of Backtest > Paper.

PAPER only: every row is an idea the system follows by itself; no order exists, nothing here approves, sizes or places
a trade, and the owner's own trades (links, positions) are never read or sent. Pure: rows are the Desk's kept session
list (router ``idea_lists``), prices are the display quote read that never waits (liquidity.prefetch_contract_quotes,
wait=False; liquidity.exit_value values a leg at the best bid or says why not), and every net comes from the one function
(paper_ledger.net_of -> option_charges.trade_net). T-3132 (finding 5): a closed row takes its fills from the session
outcomes read model's resolved fills (``fills``, the router's), the same ones the evening's ledger stores, so one trade
shows one figure; a row whose fills are not resolved yet is priced at the card's entry and its recorded exit and says so
(``fill_basis`` CARD). A cost that cannot be computed is None with its basis, never a made-up figure.
"""
from __future__ import annotations

import re
from datetime import datetime
from typing import Any

from ideas.ideas import liquidity
from shared.session import IST
from ideas.paper_ledger import (EQUITY_SIZE_BASIS, LANE_ASK, QUOTED_ENTRY, QUOTED_EXIT, equity_net, equity_product,
                                equity_quantity, lane_ask_entry, net_of)
from shared.contracts.numeric import finite_number as _num

IN_TRADE, CLOSED, WAITING, NOT_TRADED = "in_trade", "closed", "waiting", "not_traded"
WAITING_STATUSES = frozenset({"PENDING", "APPROACHING", "WATCH", "WATCH_ONLY"})
COSTS_UNAVAILABLE = "COSTS_UNAVAILABLE"
NOT_MODELLED = "NOT_MODELLED"   # the ledger's word: charges are modelled for a bought option only
BASIS_WORDS = {"BEST_BID": "BID", "BEST_ASK": "ASK", "LTP": "LAST_TRADE"}
# T-3390: why a row carries no rupee result (a priced row says None)
NO_ENTRY = "no entry price recorded"
NO_LOT = "no lot size recorded for the contract"
NO_SIZE = "no stock trade size configured (backtest.yaml equity.notional_rupees)"
NOT_MODELLED_WHY = "costs are modelled for bought options and cash stocks only"
COSTS_WHY = "costs could not be computed: a rate in costs.yaml is missing or unreadable"
NO_PRICE_WHY = "no quote or bar close stored for it"


def _iso(value: Any) -> str | None:
    return value.replace(" ", "T", 1) if isinstance(value, str) and value else None


def state_of(item: dict) -> str:
    """Which part of the card an idea belongs to, from its shown status (an idea whose contract ended is not in a trade)."""
    status = str(item.get("status") or "").upper()
    if status == "ACTIVE":
        return IN_TRADE
    if status == "CLOSED":
        return CLOSED
    return WAITING if status in WAITING_STATUSES else NOT_TRADED


def _last_priced_event(item: dict) -> dict | None:
    """The closing event of a closed idea: its last live event with a price (a voided event never counts)."""
    events = [e for e in item.get("events") or [] if not e.get("void_reason") and _num(e.get("price")) is not None]
    return events[-1] if events else None


def _plan_close(item: dict) -> tuple[float, str] | None:
    """The newest bar close the engine judged this idea on (exit_state.plan_close: [time, price]), else None."""
    last = (item.get("exit_state") or {}).get("plan_close")
    if isinstance(last, (list, tuple)) and len(last) == 2 and _num(last[1]) is not None:
        return float(last[1]), str(last[0])
    return None


def _stamp(value) -> datetime | None:
    """A Kite quote time (exchange time, IST when it carries no zone), else None."""
    try:
        at = datetime.fromisoformat(str(value).replace("Z", "+00:00").replace(" ", "T", 1))
    except (TypeError, ValueError):
        return None
    return at if at.tzinfo else at.replace(tzinfo=IST)


def equity_mark(answer, now: datetime, quiet: bool, max_age_s: float) -> tuple[dict | None, str | None]:
    """T-3390: (price, None) of an open paper stock leg from its NSE quote (one stock of the shared /api/market/quotes
    body, Kite /quote shape): in session the best bid when the depth has one (a long sells into it), else the last
    traded price; off-market the last traded price (the session's close). Stale only in session, when older than
    ``max_age_s``. (None, why) when there is no usable price."""
    quote, why = answer if isinstance(answer, tuple) and len(answer) == 2 else (None, None)
    if not isinstance(quote, dict):
        return None, why or NO_PRICE_WHY
    at = _stamp(quote.get("timestamp") or quote.get("last_trade_time"))
    depth = quote.get("depth") if isinstance(quote.get("depth"), dict) else {}
    bids = depth.get("buy") or []
    bid = _num(bids[0].get("price")) if bids and isinstance(bids[0], dict) else None
    ltp = _num(quote.get("last_price"))
    value, basis = (bid, "BID") if bid and bid > 0 and not quiet else (ltp, "LAST_TRADE")
    if value is None or value <= 0:
        return None, "the stock quote has no price"
    stale = not quiet and (at is None or (now - at).total_seconds() > max_age_s)
    return {"value": value, "at": at.isoformat() if at else None, "basis": basis, "stale": stale}, None


def mark(item: dict, answer, now: datetime, quiet: bool) -> dict | None:
    """The price an open paper leg is valued at, with its time and an honest ``stale``: the fresh best bid (ask for a
    short leg) of the quote read, else its last traded price, else the engine's newest bar close. Stale only while
    prices can move: off-market a last price is the session's last price, not an old one. None: no price at all."""
    contract = item.get("contract") or {}
    symbol = contract.get("tradingsymbol")
    quote = answer[0] if isinstance(answer, tuple) and len(answer) == 2 else None
    leg = quote.get("leg") if isinstance(quote, dict) and isinstance(quote.get("leg"), dict) else None
    fresh = leg is not None and not liquidity.quote_freshness(quote, now)[0]
    if symbol and leg is not None:
        value = liquidity.exit_value({"tradingsymbol": symbol, "side": item.get("side"), "ltp": _num(leg.get("lastPrice"))},
                                     answer, now)
        if value and value.get("price") is not None:
            live = value["basis"] != "LTP" or fresh
            return {"value": value["price"], "at": value.get("as_of"), "basis": BASIS_WORDS.get(value["basis"], "LAST_TRADE"),
                    "stale": not quiet and not live}
    bar = _plan_close(item)
    if bar is not None:
        return {"value": bar[0], "at": bar[1], "basis": "LAST_BAR", "stale": not quiet}
    return None


def price_result(item: dict, price: float, costs_cfg: dict | None, base: dict | None, exit_quoted: bool = False,
                 fills: dict | None = None, at_exit=None, equity_notional: float | None = None) -> dict:
    """The whole paper position (1 lot) at ``price``, through the paper ledger's one net: gross, R before costs, and for a
    bought option the round trip's costs and the rupees and R after them. ``fills``: this idea's resolved
    {"entry_fill", "exit_fill"} (session_outcomes.build_row), when known; a closed row then prices those fills. Costs that
    cannot be computed stay None with their basis, so a row without them is never added to an after-costs total.
    T-3390: a cash stock (kind EQUITY) is ``equity_notional`` rupees of shares (paper_ledger.equity_quantity, the
    backtest's sizing) through paper_ledger.equity_net; ``reason`` says why a row has no net (None when it has one)."""
    side = str(item.get("side") or "BUY").upper()
    sign = 1 if side == "BUY" else -1
    card = _num(item.get("leg_entry")) or _num(item.get("entry"))
    entry_info = (fills or {}).get("entry_fill") or {}
    exit_info = (fills or {}).get("exit_fill") or {}
    entry = _num(entry_info.get("price")) if _num(entry_info.get("price")) is not None else card
    fill_basis = entry_info.get("basis") if _num(entry_info.get("price")) is not None else (
        LANE_ASK if lane_ask_entry(item) else "CARD")
    exit_note = None
    if _num(exit_info.get("price")) is not None:
        # T-3893: a fill away from the recorded exit level says why (the fill's own words, else its source)
        if abs(_num(exit_info["price"]) - price) > 1e-9:
            exit_note = exit_info.get("label") or "filled at the recorded quote when the level was hit"
        price, exit_quoted = _num(exit_info["price"]), exit_info.get("basis") in QUOTED_EXIT
    stop = _num(item.get("initial_stop"))
    stop = stop if stop is not None else _num(item.get("stop"))
    lot = _num((item.get("contract") or {}).get("lot_size"))
    risk = abs(card - stop) if card is not None and stop is not None and card != stop else None
    out = {"gross_rupees": None, "gross_r": None, "costs_rupees": None, "net_rupees": None, "net_r": None,
           "cost_basis": NOT_MODELLED, "fill_basis": fill_basis, "entry_price": entry, "exit_price": price, "exit_note": exit_note,
           "reason": NO_ENTRY}
    if entry is None:
        return out
    if risk:
        out["gross_r"] = round(sign * (price - entry) / risk, 2)
    if item.get("kind") == "EQUITY":
        return _equity_result(item, out, entry, price, side, costs_cfg, risk, at_exit, equity_notional)
    if not lot or lot <= 0:
        out["reason"] = NO_LOT
        return out
    out["gross_rupees"] = round(sign * (price - entry) * int(lot), 2)
    if item.get("kind") != "OPTION" or side != "BUY":
        out["reason"] = NOT_MODELLED_WHY
        return out
    out["reason"] = COSTS_WHY
    if costs_cfg is None:
        out["cost_basis"] = COSTS_UNAVAILABLE
        return out
    money = net_of(entry, price, lot, costs_cfg, base, fill_basis in QUOTED_ENTRY, exit_quoted,   # a quoted side paid its spread
                   (item.get("contract") or {}).get("tradingsymbol"), risk, _iso(item.get("entry_at")), at_exit)
    if money["net_rupees"] is None:
        out["cost_basis"] = COSTS_UNAVAILABLE
        return out
    out.update(costs_rupees=money["costs_rupees"], net_rupees=money["net_rupees"], cost_basis="AFTER_COSTS",
               net_r=round(money["net_r"], 2) if money["net_r"] is not None else None, reason=None)
    return out


def _equity_result(item: dict, out: dict, entry: float, price: float, side: str, costs_cfg: dict | None,
                   risk: float | None, at_exit, notional: float | None) -> dict:
    """T-3390: a cash stock row: its share count (sized on the card's entry), then the one cash net after costs."""
    qty = equity_quantity(_num(item.get("leg_entry")) or _num(item.get("entry")) or entry, notional)
    if qty is None:
        out["reason"] = NO_SIZE
        return out
    product = equity_product(item.get("horizon"), _iso(item.get("entry_at")), at_exit)
    out.update(quantity=qty, size_basis=EQUITY_SIZE_BASIS, product=product,
               gross_rupees=round((1 if side == "BUY" else -1) * (price - entry) * qty, 2), reason=COSTS_WHY)
    if costs_cfg is None:
        out["cost_basis"] = COSTS_UNAVAILABLE
        return out
    money = equity_net(entry, price, qty, side, costs_cfg, product, risk)
    if money["net_rupees"] is None:
        out["cost_basis"] = COSTS_UNAVAILABLE
        return out
    out.update(costs_rupees=money["costs_rupees"], net_rupees=money["net_rupees"], cost_basis="AFTER_COSTS",
               net_r=round(money["net_r"], 2) if money["net_r"] is not None else None, reason=None)
    return out


def _row(item: dict, state: str, session: str) -> dict:
    contract = item.get("contract") or {}
    targets = [t for t in item.get("targets") or [] if _num(t) is not None]
    hit = int(_num(item.get("targets_hit")) or 0)
    opened = item.get("opened_session")
    return {"idea_id": item.get("idea_id"), "basis": "PAPER", "state": state, "status": item.get("status"),
            "symbol": item.get("symbol"), "label": contract.get("display_name") or contract.get("label") or item.get("symbol"),
            "family": item.get("family"), "kind": item.get("kind"), "side": item.get("side"),
            "lot_size": _num(contract.get("lot_size")), "horizon": item.get("horizon"), "opened_session": opened, "carried": bool(opened and opened != session),
            "entry": _num(item.get("leg_entry")) or _num(item.get("entry")), "entry_at": _iso(item.get("entry_at")),
            "stop": _num(item.get("stop")), "initial_stop": _num(item.get("initial_stop")),
            "stop_trailed": bool(item.get("stop_trailed")), "targets": targets, "targets_hit": hit,
            "next_target": targets[hit] if hit < len(targets) else None}


def _sum_block(rows: list[dict], key: str) -> dict:
    priced = [r[key] for r in rows if r.get(key) and r[key].get("net_rupees") is not None]
    with_r = [p["net_r"] for p in priced if p.get("net_r") is not None]
    return {"count": len(rows), "priced": len(priced),
            "net_rupees": round(sum(p["net_rupees"] for p in priced), 2) if priced else None,
            "net_r": round(sum(with_r), 2) if with_r else None,
            "average_r": round(sum(with_r) / len(with_r), 2) if with_r else None, "with_r": len(with_r)}


def open_contracts(items: list[dict]) -> list[dict]:
    """The contracts of the ideas in a trade: the one quote batch of a read."""
    return [i["contract"] for i in items if state_of(i) == IN_TRADE and isinstance(i.get("contract"), dict)]


def open_stocks(items: list[dict]) -> list[str]:
    """T-3390: the NSE symbols of the cash stock ideas in a trade: the one stock quote batch of a read."""
    return list(dict.fromkeys(str(i.get("symbol") or "").upper() for i in items
                              if state_of(i) == IN_TRADE and i.get("kind") == "EQUITY" and i.get("symbol")))


def build_body(items: list[dict], quotes: dict, session: str | None, costs_cfg: dict | None, base: dict | None, now: datetime,
               quiet: bool, today: str, fills: dict | None = None, stock_quotes: dict | None = None,
               equity_notional: float | None = None, max_age_s: float = 0.0, names: dict | None = None) -> dict:
    """The read's body. Rows: in a trade first, the worst open result first (the nearest to its stop), unpriced after;
    then closed, newest exit first. Waiting and not traded ideas are counts only. All sums are the server's. ``fills``:
    {idea_id: resolved fills} of closed rows (T-3132); missing = priced at the card and labelled so. T-3390:
    ``stock_quotes`` {SYMBOL: (NSE quote, reason)} of the open cash stock rows, ``equity_notional`` their size; a row in
    a trade with no price says why (``price_reason``). T-3406: ``names`` {family: the setup's own name} (My strategy
    setups, config/my_strategies.yaml) is served as ``family_names`` for the families on the card, so the page shows
    the setup's name, never its register id."""
    counts = {IN_TRADE: 0, CLOSED: 0, WAITING: 0, NOT_TRADED: 0}
    in_trade, closed = [], []
    for item in items:
        state = state_of(item)
        counts[state] += 1
        if state == IN_TRADE:
            row = _row(item, state, session or "")
            symbol = str((item.get("contract") or {}).get("tradingsymbol") or "").upper()
            if item.get("kind") == "EQUITY":
                answer = (stock_quotes or {}).get(str(item.get("symbol") or "").upper())
                row["price"], why = equity_mark(answer, now, quiet, max_age_s)
            else:
                row["price"] = mark(item, quotes.get(symbol), now, quiet)
                why = None if row["price"] else NO_PRICE_WHY
            row["price_reason"] = None if row["price"] else why
            row["open"] = (price_result(item, row["price"]["value"], costs_cfg, base, row["price"]["basis"] in ("BID", "ASK"),
                                        at_exit=now.isoformat(), equity_notional=equity_notional)
                           if row["price"] else None)
            in_trade.append(row)
        elif state == CLOSED:
            row, event = _row(item, state, session or ""), _last_priced_event(item)
            row["exit"] = {"price": _num(event.get("price")), "at": _iso(event.get("at")), "type": event.get("type")} if event else None
            row["result"] = (price_result(item, row["exit"]["price"], costs_cfg, base, False,
                                          (fills or {}).get(item.get("idea_id")), row["exit"]["at"], equity_notional)
                             if event else None)
            row["result_reason"] = None if row["result"] else "no closing price recorded"
            closed.append(row)
    in_trade.sort(key=lambda r: (not (r["open"] and r["open"]["net_r"] is not None),
                                 (r["open"] or {}).get("net_r") or 0.0))
    closed.sort(key=lambda r: (r["exit"] or {}).get("at") or "", reverse=True)
    return {"status": "OK", "basis": "PAPER", "note": "Paper: no order placed", "session": session,
            "is_today": session == today, "in_session": not quiet, "as_of": now.isoformat(), "lots": 1, "counts": counts,
            "open": {**_sum_block(in_trade, "open"),
                     "stale_prices": sum(1 for r in in_trade if r["price"] and r["price"]["stale"]),
                     "no_price": sum(1 for r in in_trade if not r["price"])},
            "closed": _sum_block(closed, "result"), "rows": in_trade + closed,
            "family_names": family_names(items, in_trade + closed, names)}


_MY_SETUP = re.compile(r"^MY_(D?EMA|SMA)_(\d+)_(\d+)_(\d+)_(BREAKOUT|BREAKDOWN)$")
_UPPER_WORDS = {"EMA", "DEMA", "SMA", "ORB", "VWAP", "ATR", "RSI", "ADX", "CE", "PE", "OI", "NIFTY", "BANKNIFTY",
                "FINNIFTY", "MIDCPNIFTY", "SENSEX", "BANKEX"}


def derived_name(family: str) -> str:
    """A plain name from a family id when no stored definition names it (a retired My strategy setup, an id no
    config lists any more): MY_DEMA_10_20_15_BREAKDOWN -> "DEMA 10/20, 15 min breakdown (my strategy)";
    SCENARIO_S3 -> "Scenario S3 (lane)"; INTRADAY_BREAKOUT -> "Intraday breakout". Never the bare register id."""
    key = str(family).upper()
    my = _MY_SETUP.match(key)
    if my:
        return f"{my[1]} {my[2]}/{my[3]}, {my[4]} min {my[5].lower()} (my strategy)"
    lane = re.match(r"^SCENARIO_(\w+)$", key)
    if lane:
        return f"Scenario {lane[1]} (lane)"
    mine = key.startswith("MY_")
    words = [w if w in _UPPER_WORDS or any(c.isdigit() for c in w) else w.lower()
             for w in (key[3:] if mine else key).split("_") if w]
    text = " ".join(words) or key
    text = text[0].upper() + text[1:]
    return f"{text} (my strategy)" if mine else text


def _stored_name(item: dict) -> str | None:
    """The setup's name the stored idea itself carries (its My strategy detail or the alert's name line)."""
    mine = item.get("my_strategy")
    payload = item.get("payload") if isinstance(item.get("payload"), dict) else {}
    detail = payload.get("detail") if isinstance(payload.get("detail"), dict) else {}
    for value in (mine, detail.get("my_strategy")):
        if isinstance(value, str) and value.strip():
            return value.strip()
        if isinstance(value, dict) and str(value.get("name") or "").strip():
            return str(value["name"]).strip()
    return None


def family_names(items: list[dict], rows: list[dict], names: dict | None) -> dict[str, str]:
    """Owner 16 Nov 2026: a plain name for EVERY family on the card, so the page needs no fallback: the configured
    name (``names``: My strategy setups, lane scenarios, the family register), else the name the stored idea carries,
    else one derived from the id (``derived_name``)."""
    stored: dict[str, str] = {}
    for item in items:
        name = _stored_name(item)
        if name and item.get("family"):
            stored.setdefault(str(item["family"]), name)
    families = sorted({str(r["family"]) for r in rows if r.get("family")})
    return {f: (names or {}).get(f) or stored.get(f) or derived_name(f) for f in families}

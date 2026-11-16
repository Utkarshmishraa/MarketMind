"""Hedges for the owner's holdings on Ideas (owner 16 Nov 2026): kind "Strategies and hedges", side hedge. A NEW
family (HOLDING_HEDGE): EXPERIMENTAL, Not certified, paper-tracked, never takeable (ideas/experimental_ideas.py).

Per holding (the trades service's holdings read; a holding the one protective-hedge rule, trades.hedges, already pairs
with a long put is skipped: nothing is suggested twice) whose stock has listed options:
* expiry: the nearest MONTHLY expiry at least ``min_days_to_expiry`` calendar days away: a listed expiry equal to the
  exchange's scheduled monthly expiry of its month (shared.contracts.fo_settlement.scheduled_monthly_expiry over
  config/derivatives_settlement.yaml, primary sources on rules.fo_expiry_days). No rule known: UNVERIFIED, no hedge
  (fails closed);
* strikes: the listed put nearest ``put_below_pct`` % under the price; the listed call nearest the middle of
  ``call_above_pct`` above it;
* three suggestions: a protective put, a covered call, a collar (the put bought, the call sold), each sized to the
  holding against the contract's lot size (Kite instrument master): a put covers whole lots, and one lot when the holding
  is smaller ("you hold 40, one lot covers 125: this over-hedges"); a call is sold only against shares held, so a holding
  under one lot gets no covered call or collar, said plainly (a call sold without the shares is a naked short);
* prices: the live book (a bought leg at the ask, a sold leg at the bid; off-market the last quotes, labelled); a leg
  without a two-sided quote means no figures, said;
* figures: cost or credit, the protection level, the upside cap, the break-even and the most it can lose to expiry
  (shared.contracts.strategy_math.payoff, EXACT at expiry, the shares and the options together), Kite's basket margin
  CALCULATION where a call is sold (the option legs alone), the events before expiry (results date when the event files
  hold it) and the settlement (stock options settle by delivery: fo_settlement);
* the F&O ban list: a stock in the ban period gets no new option position (fails closed when today's list is not
  loaded).
For the whole book: an index hedge (NIFTY puts and a put spread) sized by the beta-weighted value of the holdings:
each holding's beta = the slope of its daily log returns on the index's over ``beta_sessions`` shared sessions of the
stored day bars (shared.contracts.correlation.beta); too little history for more than ``max_unknown_share`` of the
value: no index hedge, said.
Decision support only: nothing here places, modifies or cancels an order, approves or sizes a trade.
"""
from __future__ import annotations

import asyncio
import math
from datetime import date, datetime
from typing import Any

from ideas import experimental_ideas as ex
from shared.contracts import fo_settlement as fo
from shared.contracts import strategy_math as sm
from shared.contracts.kite_names import is_index
from shared.contracts.numeric import finite_number as _num
from shared.session import IST

STRATEGIES, HEDGE = "strategies", "hedge"
PUT, CALL, COLLAR, INDEX_PUT, INDEX_SPREAD = "protective_put", "covered_call", "collar", "index_put", "index_put_spread"
NAMES = {PUT: "Protective put", CALL: "Covered call", COLLAR: "Collar", INDEX_PUT: "Index put",
         INDEX_SPREAD: "Index put spread"}


# ── contracts ────────────────────────────────────────────────────────────────────────────────────────────────────────
def _exchange(chain: list, expiry: date) -> str:
    return "BSE" if any(str(c.kite_exchange).upper() == "BFO" for c in chain if c.expiry == expiry) else "NSE"


def monthly_expiry(chain: list, underlying: str, day: date, min_days: int, facts: dict | None = None,
                   schedule=None) -> tuple[date | None, str | None]:
    """(the nearest listed monthly expiry at least ``min_days`` away, None) or (None, why). A month with no known
    exchange rule is UNVERIFIED and fails closed."""
    product = "index_monthly" if is_index(underlying) else "stock_monthly"
    for expiry in sorted({c.expiry for c in chain if (c.expiry - day).days >= min_days}):
        scheduled = fo.scheduled_monthly_expiry(_exchange(chain, expiry), product, expiry.year, expiry.month, facts,
                                                schedule=schedule)
        if scheduled is None:
            return None, (f"UNVERIFIED: no exchange rule for the {expiry:%b %Y} monthly expiry is known, so no monthly "
                          "contract is chosen")
        if scheduled == expiry:
            return expiry, None
    return None, f"no monthly expiry listed at least {min_days} days away"


def nearest(chain: list, expiry: date, option_type: str, target: float):
    """The listed contract of ``option_type`` on ``expiry`` whose strike is nearest ``target`` (None: none listed)."""
    listed = [c for c in chain if c.expiry == expiry and c.option_type == option_type]
    return min(listed, key=lambda c: (abs(float(c.strike) - target), float(c.strike))) if listed else None


def sizing(quantity: float, lot: int) -> dict:
    """The lot arithmetic: put lots (whole lots, one when the holding is smaller), call lots (whole lots of shares held
    only) and the words for each."""
    qty = float(quantity)
    full = int(qty // lot)
    rest = qty - full * lot
    q = f"{qty:,.0f}"
    if full == 0:
        put_words = f"you hold {q}, one lot covers {lot}: this over-hedges"
    elif rest > 0:
        put_words = (f"you hold {q}; {full} lot{'s' if full > 1 else ''} cover {full * lot:,}, {rest:,.0f} shares stay "
                     "unhedged")
    else:
        put_words = f"you hold {q}: {full} lot{'s' if full > 1 else ''} cover all of it"
    call_words = (f"you hold {q}, one lot needs {lot}: a call sold without the shares is a naked short, so none is "
                  "suggested" if full == 0 else put_words.replace("unhedged", "uncovered"))
    return {"put_lots": max(full, 1), "call_lots": full, "put_words": put_words, "call_words": call_words,
            "lot": lot, "quantity": qty}


def plan_holding(holding: dict, chain: list, spot: float | None, day: date, cfg: dict, *, facts: dict | None = None,
                 schedule=None, ban: dict | None = None) -> dict:
    """{state: PLANNED, expiry, put, call, sizing} or {state: HEDGED | NO_OPTIONS | NOT_POSSIBLE, reason}."""
    symbol = str(holding.get("symbol") or "").upper()
    if holding.get("hedged"):
        return {"state": "HEDGED", "symbol": symbol,
                "reason": f"already protected by {holding.get('hedge') or 'a long put'}: nothing suggested again"}
    live = [c for c in chain or [] if c.expiry >= day and c.option_type in ("CE", "PE")]
    if not live:
        return {"state": "NO_OPTIONS", "symbol": symbol,
                "reason": f"{symbol} has no listed options, so no option hedge can be built for it"}
    if ban is None or not ban.get("loaded"):
        return {"state": "NOT_POSSIBLE", "symbol": symbol,
                "reason": "today's F&O ban list is not loaded, so no stock option is suggested (fails closed)"}
    if symbol in (ban.get("symbols") or ()):
        return {"state": "NOT_POSSIBLE", "symbol": symbol,
                "reason": f"{symbol} is in the F&O ban period: no new option position can be opened in it"}
    if not spot:
        return {"state": "NOT_POSSIBLE", "symbol": symbol, "reason": "no price for the stock"}
    expiry, why = monthly_expiry(live, symbol, day, int(cfg["min_days_to_expiry"]), facts, schedule)
    if expiry is None:
        return {"state": "NOT_POSSIBLE", "symbol": symbol, "reason": why}
    low, high = (float(x) for x in cfg["call_above_pct"])
    put = nearest(live, expiry, "PE", spot * (1 - float(cfg["put_below_pct"]) / 100))
    call = nearest(live, expiry, "CE", spot * (1 + (low + high) / 200))
    lot = int((put or call).lot_size)
    return {"state": "PLANNED", "symbol": symbol, "expiry": expiry, "put": put, "call": call, "spot": spot,
            "sizing": sizing(float(holding.get("quantity") or 0), lot)}


def payload(contract) -> dict:
    from ideas.ideas.simulate import contract_payload
    return contract_payload(contract)


# ── figures ──────────────────────────────────────────────────────────────────────────────────────────────────────────
def option_leg(contract, side: str, price: float, lots: int) -> sm.Leg:
    return sm.Leg(contract.option_type, side, price, int(contract.lot_size), lots, float(contract.strike),
                  contract.expiry, exchange=contract.kite_exchange, tradingsymbol=contract.tradingsymbol)


def paper_leg(contract, side: str, price: float, lots: int, role: str) -> dict:
    return {"tradingsymbol": contract.tradingsymbol, "side": side, "quantity": int(lots * int(contract.lot_size)),
            "entry_price": price, "role": role, "contract": payload(contract)}


def _event_lines(events: dict | None, expiry: date) -> list[str]:
    ev = events or {}
    if ev.get("state") in (None, "UNAVAILABLE"):
        return [f"Events before {expiry:%d %b}: not known ({ev.get('detail') or 'no event data'})"]
    lines = [f"{e.get('kind', '').title()} on {e.get('date')}: before expiry, the option prices carry it"
             for e in ev.get("events") or [] if isinstance(e, dict) and e.get("date")]
    return lines or [f"No scheduled event found before {expiry:%d %b}"]


def _settle_line(symbol: str, day: date, facts: dict | None) -> str:
    rule = fo.settlement(symbol, day, facts)
    if rule == "PHYSICAL":
        return "Stock options settle by delivery: an option in the money at expiry moves shares at its strike"
    if rule == "CASH":
        return "Cash settled at expiry"
    return "Settlement rule UNVERIFIED for this day"


def _margin_words(margin: dict | None) -> str | None:
    m = margin or {}
    if m.get("state") == "ok":
        return f"{ex.money(m.get('final'))} (Kite margin calculation, the option legs alone; pledged shares can cover it)"
    return f"not read: {m.get('reason') or 'no answer'}" if m else None


def hedge_idea(kind: str, plan: dict, prices: dict, cfg: dict, now: datetime, *, margin: dict | None = None,
               events: dict | None = None, facts: dict | None = None) -> dict:
    """One suggestion (PUT | CALL | COLLAR) of a PLANNED holding. ``prices``: {"put" | "call": (price, quality, why)}."""
    symbol, expiry, size = plan["symbol"], plan["expiry"], plan["sizing"]
    hcfg = cfg.get("hedges") or {}
    idea = ex.base(cfg, producer=ex.HEDGES, family=hcfg.get("family") or "HOLDING_HEDGE", key=f"{symbol}:{kind}",
                   idea_kind=STRATEGIES, side=HEDGE, underlying=symbol, now=now)
    idea["label"] = f"{NAMES[kind]} · {symbol}"
    needs = {PUT: ("put",), CALL: ("call",), COLLAR: ("put", "call")}[kind]
    lots = size["put_lots"] if kind == PUT else size["call_lots"]
    words = size["put_words"] if kind == PUT else size["call_words"]
    idea["lines"] = [words[0].upper() + words[1:]]
    missing = [n for n in needs if plan.get(n) is None]
    if missing:
        return {**idea, "status": "Not possible", "lines": idea["lines"] + [f"no listed {missing[0]} on {expiry:%d %b}"]}
    if lots == 0:
        return {**idea, "status": "Not possible"}
    bad = [f"{plan[n].tradingsymbol}: {prices.get(n, (None, None, 'no quote'))[2]}" for n in needs
           if (prices.get(n) or (None,))[0] is None]
    if bad:
        return {**idea, "status": "No live price", "lines": idea["lines"] + bad}
    qty = lots * size["lot"]
    spot = float(plan["spot"])
    legs = [sm.Leg("EQ", "BUY", spot, 1, qty)]
    paper = []
    if "put" in needs:
        legs.append(option_leg(plan["put"], "BUY", prices["put"][0], lots))
        paper.append(paper_leg(plan["put"], "BUY", prices["put"][0], lots, "BOUGHT"))
    if "call" in needs:
        legs.append(option_leg(plan["call"], "SELL", prices["call"][0], lots))
        paper.append(paper_leg(plan["call"], "SELL", prices["call"][0], lots, "SOLD"))
    pay = sm.payoff(legs)
    options = [leg for leg in legs if leg.kind != "EQ"]
    net = sum(leg.signed_quantity * leg.price for leg in options)
    covered_value = spot * qty
    put_k = float(plan["put"].strike) if "put" in needs else None
    call_k = float(plan["call"].strike) if "call" in needs else None
    idea["numbers"] = ex.facts(("You pay" if net > 0 else "You receive", ex.money(abs(net))),
                               ("Of the value", f"{100 * abs(net) / covered_value:.2f}%" if covered_value else None),
                               ("Protected below", ex.price_words(put_k)), ("Capped above", ex.price_words(call_k)))
    be = pay.get("breakevens") or []
    idea["facts"] = ex.facts(
        ("Expiry", f"{expiry:%d %b %Y} (monthly)"), ("Lots", f"{lots} x {size['lot']} = {qty:,}"),
        ("Contracts", " + ".join(f"{'Buy' if o.side == 'BUY' else 'Sell'} {o.tradingsymbol} at {o.price:,.2f}"
                                 for o in options)),
        ("Price", f"{spot:,.2f}"),
        ("You pay" if net > 0 else "You receive", ex.money(abs(net))),
        ("Protection", f"below {put_k:,.2f} ({100 * (1 - put_k / spot):.1f}% under)" if put_k
         else f"only the credit ({ex.money(abs(net))})"),
        ("Upside cap", f"{call_k:,.2f} ({100 * (call_k / spot - 1):.1f}% above)" if call_k else "none: the upside stays"),
        ("Break-even", ", ".join(f"{b:,.2f}" for b in be) or None),
        ("Most it can lose to expiry", ex.money(pay.get("max_loss")) if pay.get("max_loss") != sm.UNLIMITED
         else "not capped"),
        ("Margin", "premium only: a bought option needs no margin" if kind == PUT else _margin_words(margin)))
    idea["lines"] += _event_lines(events, expiry) + [_settle_line(symbol, now.astimezone(IST).date(), facts)]
    idea["risks"] = (["The put costs its premium whether or not the stock falls"] if kind == PUT else
                     [f"Above {call_k:,.2f} the shares may be called away (delivery at expiry)",
                      "The call's credit protects only that much of a fall"] if kind == CALL else
                     [f"Between {put_k:,.2f} and {call_k:,.2f} you keep the stock's move",
                      f"Above {call_k:,.2f} the shares may be called away"])
    idea["legs"] = [f"{'Buy' if o.side == 'BUY' else 'Sell'} {int(o.lots)} lot {o.tradingsymbol} at {o.price:,.2f}"
                    for o in options]
    idea["quote_basis"] = ex.quote_basis([prices[n][1] for n in needs])
    expiry_close = _expiry_close(expiry, symbol)
    idea["paper"] = {"legs": paper, "exits": {"time_exit_at": expiry_close, "rule": "held to the expiry close"}}
    return idea


def _expiry_close(expiry: date, underlying: str) -> str | None:
    import shared.session
    try:
        return shared.session.option_expiry_at(expiry, index=is_index(underlying)).isoformat()
    except Exception:  # noqa: BLE001 - no expiry instant known: the paper position closes on no time rule (said)
        return None


def note_idea(plan: dict, cfg: dict, now: datetime) -> dict:
    """A holding that gets no suggestion, in words (no options, not possible); HEDGED holdings get none at all."""
    symbol = plan["symbol"]
    idea = ex.base(cfg, producer=ex.HEDGES, family=(cfg.get("hedges") or {}).get("family") or "HOLDING_HEDGE",
                   key=f"{symbol}:note", idea_kind=STRATEGIES, side=HEDGE, underlying=symbol, now=now)
    return {**idea, "label": f"Hedge · {symbol}", "lines": [plan["reason"]],
            "status": "No options" if plan["state"] == "NO_OPTIONS" else "Not possible"}


# ── the index hedge ──────────────────────────────────────────────────────────────────────────────────────────────────
def betas(holdings: list[dict], bars_of, index_bars: list, sessions: int) -> dict[str, tuple[float | None, str | None]]:
    """{symbol: (beta, why)}: daily log-return beta to the index over ``sessions`` shared sessions of stored day bars."""
    from shared.contracts import correlation
    ref = [(b.session, float(b.close)) for b in index_bars or []]
    out = {}
    for h in holdings:
        symbol = str(h.get("symbol") or "").upper()
        own = [(b.session, float(b.close)) for b in bars_of(symbol) or []]
        if not own or not ref:
            out[symbol] = (None, "no stored day bars")
            continue
        aligned = correlation.aligned_closes({"s": own, "i": ref})
        out[symbol] = correlation.beta(aligned["s"], aligned["i"], sessions)
    return out


def index_plan(holdings: list[dict], beta_of: dict, spot: float | None, chain: list, day: date, cfg: dict, *,
               facts: dict | None = None, schedule=None) -> dict:
    """{state: PLANNED, value, beta_value, lots, put, sold, expiry, method} or {state: NOT_POSSIBLE, reason}."""
    icfg = (cfg.get("hedges") or {}).get("index") or {}
    root = str(icfg.get("underlying") or "")
    method = (f"beta = slope of each holding's daily log returns on {root}'s over the last {icfg.get('beta_sessions')} "
              "shared sessions of stored day bars; beta-weighted value = sum of beta x value")
    rows = [(h, (_num(h.get("ltp")) or 0.0) * float(h.get("quantity") or 0)) for h in holdings]
    value = sum(v for _h, v in rows)
    if value <= 0:
        return {"state": "NOT_POSSIBLE", "reason": "no holding with a price to hedge", "method": method}
    known = [(beta_of[str(h['symbol']).upper()][0], v) for h, v in rows
             if beta_of.get(str(h["symbol"]).upper(), (None,))[0] is not None]
    unknown = value - sum(v for _b, v in known)
    if unknown / value > float(icfg.get("max_unknown_share")):
        return {"state": "NOT_POSSIBLE", "method": method, "value": value,
                "reason": (f"not enough stored history: {100 * unknown / value:.0f}% of your holdings' value has no "
                           f"beta over {icfg.get('beta_sessions')} sessions, so no index hedge is sized")}
    if not spot or not chain:
        return {"state": "NOT_POSSIBLE", "method": method, "value": value,
                "reason": f"no {root} price or no listed {root} options"}
    beta_value = sum(b * v for b, v in known) * value / (value - unknown)
    expiry, why = monthly_expiry([c for c in chain if c.expiry >= day], root, day,
                                 int((cfg.get("hedges") or {})["min_days_to_expiry"]), facts, schedule)
    if expiry is None:
        return {"state": "NOT_POSSIBLE", "method": method, "value": value, "reason": why}
    put = nearest(chain, expiry, "PE", spot * (1 - float(icfg["put_below_pct"]) / 100))
    sold = nearest(chain, expiry, "PE", float(put.strike) * (1 - float(icfg["spread_width_pct"]) / 100)) if put else None
    if put is None:
        return {"state": "NOT_POSSIBLE", "method": method, "value": value, "reason": f"no listed {root} put"}
    exact = beta_value / (spot * int(put.lot_size))
    lots = max(1, int(math.floor(exact + 0.5)))
    return {"state": "PLANNED", "root": root, "value": value, "beta_value": beta_value, "unknown_value": unknown,
            "exact_lots": exact, "lots": lots, "put": put, "sold": sold if sold is not None and sold != put else None,
            "expiry": expiry, "spot": spot, "method": method}


def index_ideas(plan: dict, prices: dict, cfg: dict, now: datetime, *, margin: dict | None = None,
                events: dict | None = None) -> list[dict]:
    """The index put and the put spread of a PLANNED index plan (``prices``: {"put" | "sold": (price, quality, why)});
    a NOT_POSSIBLE plan is one row saying why."""
    hcfg = cfg.get("hedges") or {}
    root = plan.get("root") or str((hcfg.get("index") or {}).get("underlying") or "")
    base = lambda kind: ex.base(cfg, producer=ex.HEDGES, family=hcfg.get("family") or "HOLDING_HEDGE",  # noqa: E731
                                key=f"PORTFOLIO:{kind}", idea_kind=STRATEGIES, side=HEDGE, underlying=root, now=now)
    if plan["state"] != "PLANNED":
        return [{**base(INDEX_PUT), "label": f"Index hedge · {root}", "status": "Not possible",
                 "lines": [plan["reason"], f"Method: {plan['method']}"]}]
    lots, lot, spot = plan["lots"], int(plan["put"].lot_size), float(plan["spot"])
    size = (f"beta-weighted value {ex.money(plan['beta_value'])} of {ex.money(plan['value'])} = {plan['exact_lots']:.2f}"
            f" lots of {lot} at {spot:,.2f}; {lots} lot{'s' if lots > 1 else ''} "
            + ("over-hedges" if lots > plan["exact_lots"] else "under-hedges" if lots < plan["exact_lots"] else "match"))
    out = []
    for kind in (INDEX_PUT, INDEX_SPREAD):
        idea = {**base(kind), "label": f"{NAMES[kind]} · {root} for your holdings"}
        idea["lines"] = [size[0].upper() + size[1:], f"Method: {plan['method']}"]
        if plan["unknown_value"]:
            idea["lines"].append(f"{ex.money(plan['unknown_value'])} of value has no beta: weighted as the rest")
        needs = ("put",) if kind == INDEX_PUT else ("put", "sold")
        if kind == INDEX_SPREAD and plan.get("sold") is None:
            out.append({**idea, "status": "Not possible", "lines": idea["lines"] + ["no lower put listed"]})
            continue
        bad = [n for n in needs if (prices.get(n) or (None,))[0] is None]
        if bad:
            out.append({**idea, "status": "No live price",
                        "lines": idea["lines"] + [f"{plan[n].tradingsymbol}: {prices.get(n, (0, 0, 'no quote'))[2]}"
                                                  for n in bad]})
            continue
        legs = [option_leg(plan["put"], "BUY", prices["put"][0], lots)]
        paper = [paper_leg(plan["put"], "BUY", prices["put"][0], lots, "BOUGHT")]
        if kind == INDEX_SPREAD:
            legs.append(option_leg(plan["sold"], "SELL", prices["sold"][0], lots))
            paper.append(paper_leg(plan["sold"], "SELL", prices["sold"][0], lots, "SOLD"))
        pay = sm.payoff(legs)
        net = sum(leg.signed_quantity * leg.price for leg in legs)
        k = float(plan["put"].strike)
        floor = float(plan["sold"].strike) if kind == INDEX_SPREAD else None
        idea["numbers"] = ex.facts(("You pay", ex.money(net)), ("Of the holdings", f"{100 * net / plan['value']:.2f}%"),
                                   ("Protects below", ex.price_words(k)), ("Down to", ex.price_words(floor)))
        idea["facts"] = ex.facts(
            ("Expiry", f"{plan['expiry']:%d %b %Y} (monthly)"),
            ("Contracts", " + ".join(f"{'Buy' if x.side == 'BUY' else 'Sell'} {x.tradingsymbol} at {x.price:,.2f}"
                                     for x in legs)),
            ("You pay", ex.money(net)), ("Most it pays", ex.money(pay.get("max_profit")) if kind == INDEX_SPREAD
                                         else "grows as the index falls"),
            ("Most it can lose", ex.money(pay.get("max_loss"))),
            ("Margin", "premium only: bought options need no margin" if kind == INDEX_PUT else _margin_words(margin)),
            ("Beta-weighted value", ex.money(plan["beta_value"])))
        idea["lines"] += _event_lines(events, plan["expiry"]) + ["Index options are cash settled"]
        idea["risks"] = ["An index hedge protects against a market fall, not one stock's own fall",
                         "Betas are measured on past sessions and change"]
        idea["legs"] = [f"{'Buy' if x.side == 'BUY' else 'Sell'} {lots} lot {x.tradingsymbol} at {x.price:,.2f}"
                        for x in legs]
        idea["quote_basis"] = ex.quote_basis([prices[n][1] for n in needs])
        idea["paper"] = {"legs": paper, "exits": {"time_exit_at": _expiry_close(plan["expiry"], root),
                                                  "rule": "held to the expiry close"}}
        out.append(idea)
    return out


# ── the run (reads injected) ─────────────────────────────────────────────────────────────────────────────────────────
def _prices(plan: dict, books: dict, names, now: datetime, stale: float | None, schedule) -> dict:
    side = {"put": "BUY", "call": "SELL", "sold": "SELL"}
    return {n: ex.leg_price(books.get(plan[n].tradingsymbol), side[n], now, stale, schedule)
            for n in names if plan.get(n) is not None}


async def run(reads, cfg: dict, now: datetime, schedule=None) -> tuple[list[dict], list[dict]]:
    """(ideas, skipped) of one hedge run over ``reads`` (experimental_reads.LiveReads or a test's fake)."""
    hcfg = cfg.get("hedges") or {}
    day = now.astimezone(IST).date()
    got = await reads.holdings()
    if got.get("state") != "OK":
        return [], [{"reason": got.get("reason") or "holdings not read"}]
    holdings = [h for h in got.get("holdings") or [] if isinstance(h, dict) and float(h.get("quantity") or 0) > 0]
    contracts = await reads.contracts()
    model = reads.model()
    stale = model.get("quote_stale_seconds")
    facts = fo.load_facts()
    ban = reads.ban(day)
    ideas, skipped, plans = [], [], []
    for h in holdings:
        symbol = str(h["symbol"]).upper()
        spot = _num(h.get("ltp")) or (await reads.spot(symbol))[0]
        plan = plan_holding(h, contracts.get(symbol) or [], spot, day, hcfg, facts=facts, schedule=schedule, ban=ban)
        if plan["state"] == "HEDGED":
            skipped.append({"symbol": symbol, "reason": plan["reason"]})
        elif plan["state"] != "PLANNED":
            ideas.append(note_idea(plan, cfg, now))
        else:
            plans.append(plan)
    want = [payload(p[n]) for p in plans for n in ("put", "call") if p.get(n) is not None]
    iplan = None
    icfg = hcfg.get("index") or {}
    if icfg.get("enabled") and holdings:
        root = str(icfg.get("underlying"))
        index_bars = await asyncio.to_thread(reads.daily, root)
        beta_of = await asyncio.to_thread(betas, holdings, reads.daily, index_bars, int(icfg["beta_sessions"]))
        ispot = (await reads.spot(root))[0]
        iplan = index_plan(holdings, beta_of, ispot, contracts.get(root) or [], day, cfg, facts=facts,
                           schedule=schedule)
        if iplan["state"] == "PLANNED":
            want += [payload(iplan[n]) for n in ("put", "sold") if iplan.get(n) is not None]
    books = await reads.books(want)
    for plan in plans:
        prices = _prices(plan, books, ("put", "call"), now, stale, schedule)
        events = await reads.events(plan["symbol"], plan["expiry"])
        for kind in (PUT, CALL, COLLAR):
            margin = None
            if kind != PUT and plan["sizing"]["call_lots"] and all((prices.get(n) or (None,))[0] for n in
                                                                   (("call",) if kind == CALL else ("put", "call"))):
                lots = plan["sizing"]["call_lots"]
                legs = [option_leg(plan["call"], "SELL", prices["call"][0], lots)]
                if kind == COLLAR:
                    legs.insert(0, option_leg(plan["put"], "BUY", prices["put"][0], lots))
                margin = await reads.margin(legs)
            ideas.append(hedge_idea(kind, plan, prices, cfg, now, margin=margin, events=events, facts=facts))
    if iplan is not None:
        prices = _prices(iplan, books, ("put", "sold"), now, stale, schedule) if iplan["state"] == "PLANNED" else {}
        margin = events = None
        if iplan["state"] == "PLANNED":
            events = await reads.events(iplan["root"], iplan["expiry"])
            if iplan.get("sold") is not None and all((prices.get(n) or (None,))[0] for n in ("put", "sold")):
                margin = await reads.margin([option_leg(iplan["put"], "BUY", prices["put"][0], iplan["lots"]),
                                             option_leg(iplan["sold"], "SELL", prices["sold"][0], iplan["lots"])])
        ideas += index_ideas(iplan, prices, cfg, now, margin=margin, events=events)
    return ideas, skipped

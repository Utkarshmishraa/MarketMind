"""T-2435 (owner 30 Oct 2026): YOUR WATCHLIST of outside calls. The owner gets option calls from an outside app (Liquide by
default, Telegram or any other source), searches the contract (or pastes the call), and adds it as WATCHING or BOUGHT.
MarketMind then follows the open watchlist contracts live in session: their price on the Desk, ONE alert per level and
call when the entry, the stop or a target is reached, MarketMind's own rule checks on the live price, and a bought call
linked to the owner's real Kite position (read only).

One record, no second engine: the calls and their append-only marks are ideas/outside_calls.py's store; quotes
come from the monitor worker pass's ONE batched quote read (ideas/ideas/liquidity.prefetch_contract_quotes,
engine WebSocket first, then one Insight option-quotes request: the existing limiter, single flight and backoff);
alerts are raised only by the one alert service (ideas/alerts/service.report_in); the checks are existing rule
functions only (liquidity.build_quote with risk.yaml option_quality, chase.chase_fact with risk.yaml entry, the session
schedule, intraday_regime.assess on the regime the ideas are stamped with). Time rules come only from shared.session /
ideas.clock.

OUTSIDE CALL everywhere: never a MarketMind idea, never Ready to take, never in paper_scores or the backtest, never an
approval, never sized, never an order (nothing here places, modifies or cancels one). AI is not involved.
"""
from __future__ import annotations

import logging
import re
from datetime import date, datetime
from pathlib import Path

from ideas import clock as clk
from ideas import outside_calls as oc

_log = logging.getLogger(__name__)

KIND = "OUTSIDE_CALL_LEVEL"       # the one alert kind (ideas/alerts/kinds.py lists its producer)
PRODUCER = "OUTSIDE_CALL"
CATEGORY = "OUTSIDE_CALL"
CARD_LABEL = "OUTSIDE CALL — not a MarketMind idea, never an order"
VERDICT_LABEL = "MarketMind's rule checks — not advice, you decide"
PASSES = "Passes our checks"
CONFIG_PATH = Path(__file__).resolve().parents[1] / "config" / "alerts.yaml"
SEARCH_LIMIT = 25                 # contracts listed per search (display only)


# ---------------------------------------------------------------------------------------------------------------
# Config: the one cap (alerts.yaml outside_watchlist.max_open, settings registry alerts.outside_watchlist_max_open)
# ---------------------------------------------------------------------------------------------------------------
def max_open() -> tuple[int, str | None]:
    """How many open watchlist contracts are quoted and alerted. Unreadable or not a whole number >= 0: 0 with the
    reason (fail closed: nothing is added to the quote read, the cards say why)."""
    try:
        from config_cache import load_yaml
        value = ((load_yaml(CONFIG_PATH) or {}).get("outside_watchlist") or {}).get("max_open")
    except Exception as exc:  # noqa: BLE001 - stated on the cards
        return 0, f"alerts.yaml outside_watchlist unreadable ({type(exc).__name__})"
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return 0, "alerts.yaml outside_watchlist.max_open is missing or not a whole number"
    return value, None


# ---------------------------------------------------------------------------------------------------------------
# Search over the catalogue already in memory (watch_market rows; no Kite call per keystroke)
# ---------------------------------------------------------------------------------------------------------------
_MONTH_WORDS = oc._MONTHS   # the parser's month names (one table)


def search(rows: list[dict] | None, query: str, today: date, limit: int = SEARCH_LIMIT) -> list[dict]:
    """Option contracts of the catalogue matching ``query`` ("NIFTY 22750 CE", "banknifty 51000 pe nov", "nifty 3 nov
    22750"): the name (exact, else prefix), a strike, CE/PE, a month and a day of month. Unexpired only, nearest expiry
    first, then strike. [] for an empty query."""
    words = re.findall(r"[A-Z0-9&\-]+(?:\.\d+)?", str(query or "").upper().replace("BANK NIFTY", "BANKNIFTY")
                       .replace("FIN NIFTY", "FINNIFTY"))
    if not words:
        return []
    names, numbers, side, month = [], [], None, None
    for w in words:
        if w in ("CE", "CALL"):
            side = "CE"
        elif w in ("PE", "PUT"):
            side = "PE"
        elif w in _MONTH_WORDS:
            month = _MONTH_WORDS[w]
        elif re.fullmatch(r"\d+(?:ST|ND|RD|TH)?", w):
            numbers.append(int(re.sub(r"\D", "", w)))
        elif re.fullmatch(r"\d+\.\d+", w):
            numbers.append(float(w))
        else:
            names.append(w)
    options = [r for r in rows or [] if r.get("option_type") in ("CE", "PE") and r.get("expiry")
               and str(r["expiry"])[:10] >= today.isoformat()]
    if names:
        name = names[0]
        exact = [r for r in options if str(r.get("underlying") or "").upper() == name]
        options = exact or [r for r in options if str(r.get("underlying") or "").upper().startswith(name)]
    if side:
        options = [r for r in options if r["option_type"] == side]
    if month:
        options = [r for r in options if int(str(r["expiry"])[5:7]) == month]
    strikes = [n for n in numbers if n > 31]
    days = [n for n in numbers if isinstance(n, int) and n <= 31]
    if strikes:
        options = [r for r in options if any(abs(float(r.get("strike") or 0) - s) < 1e-6 for s in strikes)]
    if days:
        options = [r for r in options if int(str(r["expiry"])[8:10]) in days]
    options.sort(key=lambda r: (str(r["expiry"])[:10], str(r.get("underlying")), float(r.get("strike") or 0),
                                r["option_type"]))
    out = []
    for r in options[:max(1, int(limit))]:
        call = {"underlying": str(r.get("underlying") or "").upper(), "expiry": str(r["expiry"])[:10],
                "strike": float(r["strike"]), "option_type": r["option_type"]}
        out.append({"instrument_token": r["instrument_token"], "tradingsymbol": r.get("symbol"),
                    "underlying": call["underlying"], "expiry": call["expiry"], "strike": call["strike"],
                    "option_type": call["option_type"], "lot_size": r.get("lot_size"), "exchange": r.get("exchange"),
                    "label": oc.contract_name(call)})
    return out


# ---------------------------------------------------------------------------------------------------------------
# The open watchlist (read only) and the contracts the worker pass quotes
# ---------------------------------------------------------------------------------------------------------------
def _expiry_of(call: dict) -> str:
    return call.get("expiry") or f"{call.get('expiry_month')}-31"


def contract_of_call(call: dict, rows: list[dict] | None) -> dict | None:
    """The Kite contract of a call: the one saved with it, else today's catalogue (a pasted call)."""
    if call.get("tradingsymbol") and call.get("instrument_token"):
        return {"tradingsymbol": str(call["tradingsymbol"]).upper(), "instrument_token": int(call["instrument_token"]),
                "lot_size": call.get("lot_size"), "strike": call.get("strike"), "option_type": call.get("option_type"),
                "underlying": call.get("underlying"), "expiry": call.get("expiry")}
    if not rows:
        return None
    found = oc.resolve_contract(call, [oc.catalogue_dump_row(r) for r in rows if r.get("exchange") in ("NFO", "BFO")])
    if not found:
        return None
    return {"tradingsymbol": str(found["tradingsymbol"]).upper(), "instrument_token": found["instrument_token"],
            "lot_size": call.get("lot_size") or found.get("lot_size"), "strike": call.get("strike"),
            "option_type": call.get("option_type"), "underlying": call.get("underlying"), "expiry": found.get("expiry")}


def open_items(trading_db: "str | Path", rows: list[dict] | None, today: date) -> dict:
    """{items, capped, cap, cap_reason}: the open watchlist (WATCHING / BOUGHT, contract not expired), newest first;
    the first ``max_open`` are watched (quoted and alerted), the rest are listed as not watched with the reason."""
    store = oc.CallStore(oc.calls_path(trading_db))
    calls, marks = store.calls(), store.marks()
    cap, cap_reason = max_open()
    items = []
    for c in reversed(calls):
        state = oc.state_of(marks.get(c["call_id"]))
        if state not in oc.OPEN_MARKS or _expiry_of(c["call"]) < today.isoformat():
            continue
        items.append({"call_id": c["call_id"], "source": c["source"], "called_at": c["called_at"],
                      "session": c["session"], "state": state, "call": c["call"],
                      "summary": oc.summary(c["call"]), "contract": contract_of_call(c["call"], rows),
                      "paper": None if oc.paper_ready(c["call"]) else oc.WATCH_ONLY_NOTE})
    for i, item in enumerate(items):
        item["watched"] = i < cap and item["contract"] is not None
        if item["contract"] is None:
            item["not_watched"] = "the contract is not in today's Kite instrument list yet"
        elif i >= cap:
            item["not_watched"] = cap_reason or f"only the newest {cap} watchlist calls get live prices and alerts"
    return {"items": items, "cap": cap, "cap_reason": cap_reason, "capped": max(0, len(items) - cap)}


def quote_contracts(items: list[dict]) -> list[dict]:
    """The watched contracts for the batched quote read (one per tradingsymbol)."""
    seen, out = set(), []
    for item in items:
        c = item.get("contract")
        if item.get("watched") and c and c["tradingsymbol"] not in seen:
            seen.add(c["tradingsymbol"])
            out.append({k: c.get(k) for k in ("tradingsymbol", "instrument_token", "lot_size", "strike", "option_type")})
    return out


# ---------------------------------------------------------------------------------------------------------------
# Price, levels and alerts (pure parts + the one service)
# ---------------------------------------------------------------------------------------------------------------
def price_of(answer, now: datetime) -> dict:
    """{price, bid, ask, at, fresh, why, age_s} of one (quote, reason) answer: the last traded price with its own
    exchange time; ``fresh`` only for a fresh live read (liquidity.read_state, the gate's own rule)."""
    from ideas.ideas import liquidity
    quote = answer[0] if isinstance(answer, tuple) and len(answer) == 2 and isinstance(answer[0], dict) else None
    leg = quote.get("leg") if quote and isinstance(quote.get("leg"), dict) else {}
    fresh, why, age = liquidity.read_state(answer, now)
    num = oc._f
    return {"price": num(leg.get("lastPrice")), "bid": num(leg.get("bidprice")), "ask": num(leg.get("askPrice")),
            "at": quote.get("timestamp") if quote else None, "fresh": bool(fresh and num(leg.get("lastPrice"))),
            "why": why, "age_s": age, "source": quote.get("source") if quote else None}


def _entry_reached(entry: dict, price: float) -> bool:
    if entry["kind"] == "ABOVE":
        return price >= entry["level"]
    if entry["kind"] == "BELOW":
        return price <= entry["level"]
    return entry["low"] <= price <= entry["high"]


def levels_reached(call: dict, price: float, entered: bool) -> list[dict]:
    """The levels ``price`` has reached: ENTRY (above / below / inside the range), then, once the call is entered
    (the entry alert fired, the call is BOUGHT, or no entry was given), STOP (price <= stop) and each target Tn
    (price >= Tn). Pure."""
    out = []
    entry = call.get("entry")
    if entry and _entry_reached(entry, price):
        out.append({"key": "ENTRY", "level": entry["level"], "word": "the entry"})
        entered = True
    if not entered and entry:
        return out
    if call.get("stop") is not None and price <= float(call["stop"]):
        out.append({"key": "STOP", "level": float(call["stop"]), "word": "the stop"})
    for i, t in enumerate(call.get("targets") or [], start=1):
        if price >= float(t):
            out.append({"key": f"T{i}", "level": float(t), "word": f"target {i}"})
    return out


def ref(call_id: str, key: str) -> str:
    """The producer ref of one level of one call: the alert service keeps it forever, so a level alerts once."""
    return f"outside:{call_id}:{key}"


def in_session(now: datetime) -> bool:
    """Level alerts only while prices can move on a verified session day (shared.session; unverified fails closed)."""
    import shared.session
    ist = now.astimezone(clk.IST)
    return shared.session.session_of(ist) == ist.date() and shared.session.quiet_since(ist) is None


def facts(item: dict, quote: dict, now: datetime, entered: bool):
    """The alert facts of one watched call at one fresh price (pure; the service decides and dedupes)."""
    from ideas.alerts.model import Fact
    call = item["call"]
    price = quote["price"]
    at = None
    try:
        at = datetime.fromisoformat(str(quote.get("at")).replace("Z", "+00:00")) if quote.get("at") else None
    except ValueError:
        at = None
    out = []
    for lv in levels_reached(call, price, entered or item["state"] == "BOUGHT"):
        severity = "critical" if lv["key"] == "STOP" and item["state"] == "BOUGHT" else "action"
        title = (f"Your outside call ({item['source']}): {call['contract']} reached {lv['word']} {lv['level']:g} "
                 f"(now {price:g})")
        out.append(Fact(kind=KIND, subject=f"outside:{item['call_id']}:{lv['key']}", severity=severity,
                        producer=PRODUCER, producer_ref=ref(item["call_id"], lv["key"]), at=now, data_as_of=at,
                        data_source=quote.get("source"), symbol=call.get("underlying"), title=title,
                        category=CATEGORY, tradingsymbol=item["contract"]["tradingsymbol"],
                        detail={"call_id": item["call_id"], "level": lv["key"], "level_price": lv["level"],
                                "price": price, "state": item["state"], "source": item["source"],
                                "label": CARD_LABEL, "outside_call": True}))
    return out


def reported_levels(conn, call_ids) -> set[str]:
    """The producer refs of the levels already alerted (read only)."""
    ids = [c for c in call_ids if c]
    if not ids or conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='alert_refs'").fetchone() is None:
        return set()
    out = set()
    for cid in ids:
        out.update(r[0] for r in conn.execute("SELECT producer_ref FROM alert_refs WHERE producer_ref LIKE ?",
                                              (f"outside:{cid}:%",)))
    return out


def report_levels_in(conn, items: list[dict], answers: dict, now: datetime, bus=None) -> dict:
    """The worker pass: one alert per level and call through the one alert service, only in session and only on a
    fresh live price. Returns decision counts ({} off-market)."""
    if not items or not in_session(now):
        return {}
    from ideas.alerts import service
    done = reported_levels(conn, [i["call_id"] for i in items])
    cfg = service.load_config()
    counts: dict[str, int] = {}
    for item in items:
        if not item.get("watched"):
            continue
        quote = price_of((answers or {}).get(item["contract"]["tradingsymbol"]), now)
        if not quote["fresh"]:
            continue
        entered = ref(item["call_id"], "ENTRY") in done or not item["call"].get("entry")
        for fact in facts(item, quote, now, entered):
            if fact.producer_ref in done:
                continue
            out = service.report_in(conn, fact, now, bus, cfg)
            done.add(fact.producer_ref)
            counts[out["decision"]] = counts.get(out["decision"], 0) + 1
    return counts


# ---------------------------------------------------------------------------------------------------------------
# MarketMind's rule checks (existing rule functions only; never an approval)
# ---------------------------------------------------------------------------------------------------------------
def _close_at(now: datetime) -> datetime | None:
    import shared.session
    sched = shared.session.load()
    day = now.astimezone(clk.IST).date()
    fo = sched.window(day, "FO")
    return sched.at(day, fo[1]) if fo else None


def market_view(call: dict, regime: dict | None, now: datetime, skips: list[str]) -> dict:
    """MarketMind's own market view against the call's side: the intraday regime the ideas are stamped with
    (``regime`` = the Orchestrator's regime source, NIFTY 5-minute evidence) judged by intraday_regime.assess, the ideas'
    own rule (a bought CE is bullish, a bought PE bearish). AGAINST is a skip reason only when that rule's hold
    (ideas.yaml intraday_regime.hold_against) is on, exactly as for MarketMind's ideas; otherwise it is a stated fact."""
    from ideas.ideas import intraday_regime
    fact = intraday_regime.assess("OPTION", "BUY", {"option_type": call.get("option_type")}, regime, now,
                                  intraday_regime.settings())
    if fact["held"]:
        skips.append(f"against MarketMind's market view: {fact['label']}")
    ok = {intraday_regime.WITH: True, intraday_regime.AGAINST: False}.get(fact["alignment"])
    return {"check": "Market view", "ok": ok, "text": fact["label"].replace("this idea is", "this call is")}


def verdict(call: dict, contract: dict | None, answer, now: datetime, regime: dict | None = None) -> dict:
    """{label, passes, text, checks, quote}: liquidity (the Desk's build_quote with risk.yaml option_quality), the
    chase (chase.chase_fact with risk.yaml entry.max_premium_chase_percent / min_risk_reward), the risk of one lot to
    the stop (advisory, D-006), the time left to the F&O close, the sessions to expiry and MarketMind's market view
    (market_view). "Skip: <reasons>" when a rule says so; without a fresh price nothing is judged as passing. Never an
    approval, never sized, never an order."""
    import shared.session
    from ideas.ideas import chase, liquidity, risk_gate
    from ideas.ideas.monitor import option_quality
    checks, skips = [], []
    quote = price_of(answer, now) if answer is not None else {"price": None, "fresh": False, "why": "no quote read"}
    if contract is None:
        skips.append("the contract is not in today's Kite instrument list")
    raw = answer[0] if isinstance(answer, tuple) and len(answer) == 2 and isinstance(answer[0], dict) else None
    if contract is not None:
        built = liquidity.build_quote(liquidity.chain_from_contract_quote(raw, contract.get("underlying") or "")
                                      if raw else None, contract, option_quality(), now)
        if built["verdict"] == liquidity.OK:
            checks.append({"check": "Liquidity", "ok": True,
                           "text": f"spread {built['spread_pct']:g}%, volume and open interest within our limits"})
        else:
            why = "; ".join(built.get("reasons") or []) or "no live quote"
            checks.append({"check": "Liquidity", "ok": False, "text": why})
            skips.append(("thin: " if built["verdict"] == liquidity.THIN else "cannot judge liquidity: ") + why)
    risk = (risk_gate.load_config()[0] or {}).get("entry") or {}
    entry, lot = call.get("entry"), (contract or {}).get("lot_size") or call.get("lot_size")
    buy = quote.get("ask") or quote.get("price")
    if entry and quote.get("fresh") and buy:
        fact = chase.chase_fact(entry=entry["level"], stop=call.get("stop"), targets=call.get("targets") or [],
                                price=buy, lot=lot or 1, basis="live buy price",
                                chase_limit_pct=risk.get("max_premium_chase_percent"), min_rr=risk.get("min_risk_reward"))
        if fact:
            past = fact["state"] == chase.PAST
            text = (f"buy price {buy:g} is {fact['pct']:g}% {'past' if past else 'short of'} the entry {entry['level']:g}"
                    + (f"; reward:risk to target 1 from here {fact['rr_t1']:g}" if fact.get("rr_t1") is not None else ""))
            checks.append({"check": "Chase", "ok": fact["tone"] != "act", "text": text})
            if fact["tone"] == "act":
                skips.append(f"chasing: {text} (limit {risk.get('max_premium_chase_percent')}% / reward:risk "
                             f"{risk.get('min_risk_reward')})")
    elif entry:
        checks.append({"check": "Chase", "ok": None, "text": "no fresh buy price, so the chase is not checked"})
    if entry and call.get("stop") is not None and lot:
        per_lot = round((entry["level"] - float(call["stop"])) * int(lot), 2)
        checks.append({"check": "Risk for one lot", "ok": None,
                       "text": f"₹{per_lot:,.0f} to the stop ({lot} units); advisory, no personal limit is set"})
    close = _close_at(now)
    left = (close - now).total_seconds() / 60 if close else None
    if left is None:
        checks.append({"check": "Time left", "ok": None, "text": "not a verified session day: no session time left"})
    elif left <= 0:
        checks.append({"check": "Time left", "ok": None, "text": "the market is closed for today"})
    else:
        checks.append({"check": "Time left", "ok": None, "text": f"{left:.0f} min to the F&O close (flat by close)"})
    expiry = (contract or {}).get("expiry") or call.get("expiry")
    if expiry:
        try:
            sessions = shared.session.trading_sessions_to_expiry(now.astimezone(clk.IST).date(), date.fromisoformat(str(expiry)[:10]))
            checks.append({"check": "Expiry", "ok": None, "text": f"{sessions} trading sessions to expiry ({str(expiry)[:10]})"})
        except Exception:  # noqa: BLE001 - an unverified calendar is said, never guessed
            checks.append({"check": "Expiry", "ok": None, "text": f"expiry {str(expiry)[:10]}; sessions not verified"})
    checks.append(market_view(call, regime, now, skips))
    if not quote.get("fresh"):
        skips.append(f"no fresh price to check against ({quote.get('why') or 'no quote'})")
    passes = not skips
    return {"label": VERDICT_LABEL, "passes": passes,
            "text": PASSES if passes else "Skip: " + "; ".join(dict.fromkeys(skips)),
            "checks": checks, "quote": quote, "at": now.isoformat(),
            "never": "never an approval, never Ready to take, never sized, never an order"}


# ---------------------------------------------------------------------------------------------------------------
# The Desk card view (GET, read only)
# ---------------------------------------------------------------------------------------------------------------
def _distance(price: float | None, level: float | None) -> dict | None:
    if price is None or level is None:
        return None
    return {"level": level, "points": round(level - price, 2), "pct": round((level - price) / price * 100, 1) if price else None}


def position_for(symbol: str | None, body) -> dict | None:
    """The Kite position on this contract from the Tracker's positions body (read only): the open one first."""
    if not symbol or not isinstance(body, dict):
        return None
    rows = [r for r in body.get("items") or [] if isinstance(r, dict)
            and str(r.get("tradingsymbol") or "").upper() == symbol.upper()]
    if not rows:
        return None
    row = next((r for r in rows if r.get("status") == "OPEN"), rows[0])
    return {k: row.get(k) for k in ("tradingsymbol", "status", "quantity", "lots", "avg_price", "ltp", "pnl",
                                     "unrealised", "realised", "position_id", "opened_at")}


def card(item: dict, answer, now: datetime, positions=None, positions_reason: str | None = None,
         alerted: set[str] | None = None, regime: dict | None = None) -> dict:
    """One watchlist card: price with its time, distances to entry / stop / targets, state, source, the rule checks
    (re-judged on this price), the levels already alerted and, for a BOUGHT call, the linked Kite position."""
    call, contract = item["call"], item.get("contract")
    quote = price_of(answer, now) if answer is not None else {"price": None, "fresh": False, "at": None,
                                                              "why": item.get("not_watched") or "no quote read yet"}
    price = quote.get("price")
    entry = call.get("entry")
    out = {"call_id": item["call_id"], "source": item["source"], "state": item["state"], "summary": item["summary"],
           "contract": call["contract"], "tradingsymbol": (contract or {}).get("tradingsymbol"),
           "called_at": item["called_at"], "label": CARD_LABEL, "watched": item.get("watched", False),
           "not_watched": item.get("not_watched"), "paper": item.get("paper"),
           "price": price, "price_at": quote.get("at"), "fresh": quote.get("fresh", False),
           "price_note": None if quote.get("fresh") else (quote.get("why") or "no live price"),
           "entry": _distance(price, entry["level"]) if entry else None,
           "entry_kind": entry["kind"] if entry else None,
           "stop": _distance(price, call.get("stop")),
           "targets": [_distance(price, float(t)) for t in call.get("targets") or []],
           "alerted": sorted(k.rsplit(":", 1)[1] for k in alerted or set() if k.startswith(f"outside:{item['call_id']}:")),
           "verdict": verdict(call, contract, answer, now, regime) if contract else None}
    if item["state"] == "BOUGHT":
        pos = position_for((contract or {}).get("tradingsymbol"), positions)
        out["position"] = pos
        out["position_note"] = (None if pos else (positions_reason or "no Kite position on this contract today"))
    return out


async def view(trading_db: "str | Path", rows, quotes, positions=None,
               now: datetime | None = None, regime: dict | None = None) -> dict:
    """GET body: the open watchlist cards. ``rows``: the instrument catalogue, or an async loader of it (asked only when
    an open call has no saved contract, see below). ``quotes(contracts)`` is the display read (no wait: stream, cache,
    the stored quote off-market); ``positions()`` -> (Tracker body, reason). Read only.

    Live 31 Oct (browser p95 850 ms, 13 ms warm): every first read after a start waited for the whole Kite instrument
    catalogue (two market-data instrument lists, ~3.5 MB NFO, and their parse) although a call saved from the search
    carries its own contract and an empty watchlist needs none. The catalogue is now loaded only for an open call
    without a saved contract (a pasted call, contract_of_call)."""
    import asyncio
    now = now or clk.now(clk.IST)
    day = now.astimezone(clk.IST).date()
    if callable(rows):
        loader, rows = rows, None
        listed = await asyncio.to_thread(open_items, trading_db, None, day)
        if any(item["contract"] is None for item in listed["items"]):
            rows = await loader()
            listed = await asyncio.to_thread(open_items, trading_db, rows, day)
    else:
        listed = await asyncio.to_thread(open_items, trading_db, rows, day)
    items = listed["items"]
    wanted = quote_contracts(items)
    answers, quote_failed = {}, None
    if wanted:
        try:
            answers = await quotes(wanted)
        except Exception as exc:  # noqa: BLE001 - every card says the price is unavailable
            quote_failed = f"price read failed ({type(exc).__name__})"
    body, reason = (None, None)
    if positions is not None and any(i["state"] == "BOUGHT" for i in items):
        body, reason = await positions()
    alerted = await asyncio.to_thread(_alerted_refs, trading_db, [i["call_id"] for i in items])
    cards = []
    for item in items:
        sym = (item.get("contract") or {}).get("tradingsymbol")
        answer = answers.get(sym) if item.get("watched") and sym else None
        if answer is None and quote_failed and item.get("watched"):
            answer = (None, quote_failed)
        cards.append(card(item, answer, now, body, reason, alerted, regime))
    return {"label": CARD_LABEL, "as_of": now.isoformat(), "in_session": in_session(now), "cards": cards,
            "cap": listed["cap"], "capped": listed["capped"], "cap_reason": listed["cap_reason"],
            "orders": "none: an outside call never places, modifies or cancels an order",
            "mixed_into_marketmind_scores": False}


def _alerted_refs(trading_db: "str | Path", call_ids: list[str]) -> set[str]:
    """The level refs already alerted, read from the alert store (the decisions database; read only)."""
    from shared.observability.sqlite_pool import pooled_connection
    path = Path(trading_db)
    if not call_ids or not path.is_file():
        return set()
    try:
        with pooled_connection(path, busy_ms=500, foreign_keys=False) as conn:
            return reported_levels(conn, call_ids)
    except Exception:  # noqa: BLE001 - the card then lists no alerted level
        _log.warning("outside_watchlist_alerts_unreadable", exc_info=True)
        return set()

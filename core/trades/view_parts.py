"""The parts of the Trades page's one prepared read (owner 8 Nov 2026, Trades rebuild): open positions, today and week
totals, closed trades and the sync line, each built from what the tracker already serves (``positions`` with status
all, the closed legs' list facts). Every figure is the tracker's; this module picks and names them, one status word per
row, and says "not known" with the reason instead of a number it does not have. Pure functions: no I/O, no clock.
Read-only: nothing here places, modifies or cancels an order."""
from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from shared.contracts import kite_session
from shared.contracts.kite_session import account_meta, book_account, item_account
from shared.contracts.session_date import IST
from trades import fills_basis, view_file, view_lines
from trades.personal_config import tracked_tag
from trades.personal_rules import _parse
from shared.contracts.numeric import parse_number

# the verdict's reason -> the open row's one status word (personal_rules.verdict_for)
VERDICT_WORDS = {"STOP": "stop hit", "STOP_HIT_RECORDED": "stop hit", "ALL_TARGETS": "targets hit",
                 "STOP_DOUBT": "price doubted",   # T-3910: a price through the stop the stop read does not believe
                 "TARGET_REACHED": "target hit", "WITHIN_RULES": "hold", "RULES_BROKEN_ADVISORY": "hold",
                 "TARGETS_UNDER_AVERAGE": "hold",   # T-4031: targets at or past the average after adds: no hit
                 "HEDGE_LEG": "protection"}   # T-3356: a protective hedge leg (trades.hedges), judged by the pair
CLOSED_DAYS = 30   # the closed trades listed: the last 30 calendar days (the list facts of each leg)


def _sign(side: Any) -> int:
    return -1 if str(side or "").upper() == "SELL" else 1


def _ist_day(value: Any) -> str | None:
    at = _parse(value)
    return at.astimezone(IST).date().isoformat() if at else None


def now_block(item: dict) -> dict:
    """The open row's Now: the live price in session, the last close with its time off-market (the tracker's one
    price block, position_price); never empty: no price says why."""
    price = item.get("price") or {}
    ltp = parse_number(price.get("ltp")) if price else parse_number(item.get("ltp"))
    state = str(price.get("state") or "")
    if ltp is None:
        return {"price": None, "at": None, "word": "not known", "help": price.get("label") or "No price read yet."}
    word = ("last close" if state == "market closed" else "stale" if price.get("stale")
            else state or "delayed")
    return {"price": ltp, "at": price.get("price_at") or item.get("price_at"), "word": word,
            "help": price.get("label") or "Price from your Kite positions read."}


def _next_target(item: dict, ltp: float | None, stop: float | None = None) -> float | None:
    """The next target to reach: beyond the price now AND beyond the stop in force. T-3811 (live 17 Nov: "Stop 125.25
    Target 125.25"): a trailing stop moved up to a target's price makes that target the stop, never the next target."""
    numbered = [(n, t) for n, t in enumerate((parse_number(v) for v in ((item.get("levels") or {}).get("targets") or [])),
                                             start=1) if t is not None]
    if not numbered:
        return None
    # T-3922 (live 17 Nov, NIFTY 17 Nov 25000 Call: "Target 2 hit 11:17", price back at 447.50, Target still T2
    # 452.45): a target recorded as reached stays reached when the price comes back under it (the verdict's rule and
    # the ladder's): the next target is the first one NOT yet reached
    reached = view_file.target_hits(item)
    s = _sign(item.get("side"))
    ahead = [t for n, t in numbered if n not in reached
             and (ltp is None or s * (t - ltp) > 0) and (stop is None or s * (t - stop) > 0)]
    return (min(ahead, key=lambda t: s * t) if ahead else numbered[-1][1])


def pnl_unknown(item: dict, ltp: float | None) -> str | None:
    """Why an open row has no P&L, None when it has one. T-4013 (live 19 Nov: "No price read yet" beside "Now 208.20
    live"): with a price, the missing part is the trade's fills (its entry is then Kite's blended average, shown as
    the labelled estimate), never the price."""
    if parse_number(item.get("pnl")) is not None:
        return None
    if ltp is None:
        return "No price read yet, so no P&L."
    return ("Your Kite fills for this trade are not read yet, so its P&L from your fills is not known; the estimate "
            "uses your Kite average entry.")


def open_unknown(items: list[dict]) -> str | None:
    """T-4013: why an account's Open P&L is not known, naming the positions (the first three), for the page."""
    lines = []
    for item in items:
        if parse_number(item.get("pnl")) is None:
            name = item.get("name") or item.get("tradingsymbol") or "A position"
            lines.append(f"{name}: {'no price read yet' if now_block(item)['price'] is None else 'its Kite fills are not read yet'}")
    if not lines:
        return None
    more = len(lines) - 3
    return "; ".join(lines[:3]) + (f"; and {more} more" if more > 0 else "") + "."


def first_stop(item: dict, stop: float | None) -> float | None:
    """T-4254: the rule's first stop of an open leg when the stop in force is a trailed one, else None."""
    levels = item.get("levels") or {}
    first = parse_number(levels.get("stop")) if levels.get("status") == "AVAILABLE" else None
    return first if first is not None and stop is not None and first != stop else None


def open_row(item: dict) -> dict:
    now = now_block(item)
    risk = item.get("risk_now") or {}
    levels = item.get("levels") or {}
    stop = parse_number(risk.get("stop"))
    if stop is None:
        stop = parse_number(levels.get("current_stop")) if parse_number(levels.get("current_stop")) is not None else parse_number(levels.get("stop"))
    verdict = item.get("verdict") or {}
    word = ("no stop" if stop is None else "stale" if now["word"] == "stale"
            else VERDICT_WORDS.get(verdict.get("reason"), "hold"))
    if word == "stop hit" and verdict.get("back"):
        word = "stop touched"   # T-3910: the stop was hit earlier and the price is back on its good side now
    hedge = item.get("hedge") if isinstance(item.get("hedge"), dict) else None
    protection = bool(hedge) and hedge.get("role") == "PROTECTION"
    if protection:   # T-3356: the protection leg shows the pair's stop and no money-at-its-own-stop line
        stop, word = parse_number(verdict.get("stop")), "protection"
    expired = item.get("expired") if isinstance(item.get("expired"), dict) else None
    if expired:   # T-3398: the contract's expiry day has ended: settled, P&L final, no stop, target or risk at a stop
        stop, word = None, "expired"
    user = item.get("user_plan") or {}
    plan = user.get("exit_at")
    return {"id": item.get("id"), "name": item.get("name") or item.get("tradingsymbol"),
            "symbol": item.get("tradingsymbol"), "exchange": item.get("exchange"), "side": item.get("side"),
            "underlying": item.get("underlying"),
            "product": item.get("product"), "qty": parse_number(item.get("quantity")), "lots": parse_number(item.get("lots")),
            "entry": parse_number(item.get("avg_price")), "now": now, "pnl": parse_number(item.get("pnl")),
            "pnl_pct": parse_number(item.get("pnl_pct")),
            "pnl_help": pnl_unknown(item, now["price"]),
            # T-4031: targets under the average after adds: the next target is the first one past the average
            "stop": stop, "target": None if expired or protection else (   # T-4256: a protection leg has no premium target
                parse_number(verdict.get("next_target")) if verdict.get("reason") == "TARGETS_UNDER_AVERAGE"
                else _next_target(item, now["price"], stop)),
            "plan_exit": None if expired else plan, "expired": expired,
            # T-4254: where the stop in force started when the rule trailed it (None while it is the first stop)
            "stop_first": None if protection or expired else first_stop(item, stop),
            # D-41: where the stop at entry came from ("stop from the idea's signal"), the one phrase (stop_words)
            "stop_note": None if protection or expired else ((item.get("level_sources") or {}).get("mia") or {}).get("stop_note"),
            "plan": {k: user.get(k) for k in ("stop", "targets", "exit_at", "source")},   # your own plan (the form)
            "opened_at": item.get("opened_at"), "carried": bool(item.get("carried")), "word": word,
            # owner 9 Nov 2026: one line each, its sentence behind the ?
            # T-3874: a protection leg is judged by its pair's stop: no stop-keeps line of its own
            "keep": None if protection or expired else view_lines.keep(item), "alert": view_lines.latest_alert(item), "gift": view_lines.gift_leg(item),
            "help": expired["text"] if expired else verdict.get("headline") or (risk.get("text") if stop is None else None),
            # T-3356: the protective hedge this leg belongs to (group id and role; the groups are the part's `groups`)
            "hedge": hedge, "stop_of": "pair" if protection else None,
            # owner 11 Nov 2026: the old card's money at the stop, chips, booked lots and the trade file's cards
            "risk": None if protection or expired else view_file.risk(item),
            "chips": [c for c in view_file.chips(item) if not (expired and c.get("key") == "expiry")],
            "booked": view_file.booked(item),
            "estimate": view_file.estimate(item), "broken_count": len(verdict.get("rules_broken") or []),
            "file": view_file.file_facts(item),
            # T-3420: the system's shadow GTT plan (lots, trail stop, events) and You vs system; never an order
            # T-3876: the plan's trail is the shadow plan's own; the row's one stop in force rides with it, so the card
            # never shows the shadow trail as a second "stop now"
            "gtt_plan": None if expired or protection or not item.get("gtt_plan") else {
                **item["gtt_plan"], "stop_in_force": stop},
            # T-3313: whose Kite account (only when more than one is registered: the tracker sets it then)
            **({"account": item["account"]} if item.get("account") else {})}


def closed_row(item: dict) -> dict:
    entry, exit_ = parse_number(item.get("entry_price")), parse_number(item.get("exit_price"))
    net = parse_number(item.get("net_since_entry"))
    pct = (round(_sign(item.get("side")) * (exit_ - entry) / entry * 100, 2)
           if entry and exit_ is not None else None)
    # T-2389: shares sold from your holdings are a sale, not a trade with a result to judge
    word = ("sold from holdings" if item.get("close_kind") == "SOLD_FROM_HOLDINGS" else "not known" if net is None
            else "won" if net > 0 else "lost" if net < 0 else "flat")
    return {"id": item.get("id"), "rev": item.get("rev"), "name": item.get("name") or item.get("tradingsymbol"),
            "symbol": item.get("tradingsymbol"), "side": item.get("side"), "product": item.get("product"),
            "underlying": item.get("underlying"), "qty": parse_number(item.get("quantity")), "entry": entry, "exit": exit_, "net": net, "pct": pct,
            "r": parse_number(item.get("r_net")) if parse_number(item.get("r_net")) is not None else parse_number(item.get("r_multiple")),
            "entry_at": item.get("entry_at"), "exit_at": item.get("exit_at"), "day": _ist_day(item.get("exit_at")),
            "word": word,
            "help": None if net is not None else closed_unknown(item, entry, exit_),
            # owner 11 Nov 2026: the old list's Rule broken and No stop chips count these
            "broken": [c.get("label") or c.get("id") for c in ((item.get("review") or {}).get("checks") or [])
                       if isinstance(c, dict) and c.get("status") == "BROKEN"],
            "no_stop": item.get("outcome") == "NO_STOP_RECORDED" or (item.get("stop") is None and "outcome" in item),
            "gtt": (item.get("gtt_plan") or {}).get("vs"),   # T-3420: You vs the system's shadow GTT plan
            # T-3391: a tracked account's closed leg is labelled and kept out of the book's week
            **({"account": tag} if (tag := tracked_tag(item.get("position_key"))) else {})}


def closed_unknown(item: dict, entry: float | None, exit_: float | None) -> str:
    """Why a closed row has no net. T-4170 (live 19 Nov: "Net not known: ... (entry, exit or quantity unknown)" beside
    "In 34.00 · Out 30.00 · 275 qty"): when the row shows its In, Out and quantity the missing part is the trade's
    Kite fills (so its charges and exact result), never those three; the line says so and gives what they come to
    before charges, labelled an estimate. Any other reason is the tracker's own."""
    reason = item.get("net_since_entry_reason") or "Its fills were not read."
    qty = parse_number(item.get("quantity"))
    if reason != fills_basis.NO_FILLS_PNL_REASON or entry is None or exit_ is None or not qty:
        return reason
    gross = round(_sign(item.get("side")) * (exit_ - entry) * abs(qty), 2)
    return ("its Kite fills were not read, so its charges and exact result are not known. From the In and Out shown: "
            f"about {'+' if gross >= 0 else '-'}{view_file._money(gross)} before charges (an estimate)")


def week_start(session: str) -> date:
    """Monday of the week of ``session`` (an ISO session day from the tracker's calendar, shared.session)."""
    day = date.fromisoformat(session)
    return day - timedelta(days=day.weekday())


def tally(rows: list[dict]) -> dict:
    nets = [r["net"] for r in rows]
    known = [n for n in nets if n is not None]
    return {"net": round(sum(known), 2) if known or not nets else None, "trades": len(rows),
            "won": sum(1 for n in known if n > 0), "lost": sum(1 for n in known if n < 0),
            "unknown": len(nets) - len(known)}


def totals(positions: dict, closed: list[dict], account: str | None = None, kite_read: dict | None = None) -> dict:
    """Today (the tracker's one day net of the figures' session) and this week (the legs closed since Monday, net of
    charges, plus what is open now) of ONE Kite ``account`` (T-3419; default the main book's). One computation, every
    screen shows these. T-3391: two accounts are never mixed: the book's day net is the tracker's headline; a tracked
    account's is its own (``day_net.tracked``), its trade counts those of its own legs closed that session."""
    account = account or book_account().id
    day = positions.get("day") or {}
    view = day.get("view") or {}
    session = view.get("session") or day.get("date")
    net = day.get("day_net") or {}
    mine = [r for r in closed if item_account(r) == account]
    open_items = [i for i in positions.get("items") or []
                  if str(i.get("status")).upper() == "OPEN" and item_account(i) == account
                  and not i.get("expired")]   # committee review 13 Nov 2026: an expired leg is settled, booked, not open
    open_pnls = [parse_number(i.get("pnl")) for i in open_items]
    open_now = None if None in open_pnls else round(sum(open_pnls), 2)
    base = {"label": view.get("words") or "Today", "is_today": view.get("is_today", True), "open": open_now,
            "open_reason": open_unknown(open_items)}   # T-4013: which position is not known, and what of it
    kite = kite_m2m(kite_read, account, session)   # T-3584: Kite's own m2m first, ours the fallback
    # One won/lost rule everywhere (owner 16 Nov 2026): a closed trade is won or lost by its NET result after
    # charges, counted by tally() over the closed rows; today, the week and the 30-day list differ only in window.
    # The fills day summary's wins/losses count gross realised before charges, so they are not used here.
    t = tally([r for r in mine if session and r.get("day") == session])
    if account == book_account().id:
        today = {**base, "net": parse_number(net.get("value")), "charges": parse_number(net.get("charges")),
                 "trades": t["trades"], "won": t["won"], "lost": t["lost"],
                 "word": _day_word(net), "help": net.get("reason") or net.get("label"), **_m2m(net, kite)}
        today.update(after_charges(today, net))
    else:
        own = next((a for a in net.get("tracked") or [] if isinstance(a, dict) and a.get("account") == account), {})
        today = {**base, "net": parse_number(own.get("value")), "charges": parse_number(own.get("charges")),
                 "trades": t["trades"], "won": t["won"],
                 "lost": t["lost"], "word": _day_word(own),
                 "help": own.get("words") or "This account's own trades today, after charges.", **_m2m(own, kite)}
        today.update(after_charges(today, own))
    who = {"account": account_meta(account)} if len(kite_session.ACCOUNTS) > 1 else {}
    if not session:
        return {**who, "today": today, "week": {"state": "unreadable", "word": "could not be read",
                                                "help": "The session of these figures is not known yet."}}
    start = week_start(session)
    t = tally([r for r in mine if r.get("day") and start.isoformat() <= r["day"] <= session])
    week = {"label": f"Week from {start:%a} {start.day} {start:%b}", "from": start.isoformat(), "to": session, **t,
            "open": open_now, "word": "not known" if t["unknown"] else _money_word(t["net"]),
            "help": (f"{t['unknown']} {'trades' if t['unknown'] > 1 else 'trade'} this week {'have' if t['unknown'] > 1 else 'has'} "
                     "no net yet (fills not read)." if t["unknown"] else
                     "Closed this week, after charges. Open P&L is apart.")}
    return {**who, "today": today, "week": week}


def after_charges(today: dict, net: dict) -> dict:
    """T-4013 (owner 17 Nov 2026: a true "today after charges" beside the P&L from entry): today's move (``m2m``: Kite's
    own m2m, else the one worked out from your fills, ``m2m_source``) less today's charges (``charges``: the charges
    of today's orders of this account, fills_basis.day_net). Either part unknown: no figure, the reason names the part
    (never a guess); before the day's first positions read: no figure for today."""
    if net.get("state") == "NO_READ_TODAY":
        return {"after_charges": None, "after_charges_reason": net.get("reason") or "no positions read yet today"}
    m2m, charges = parse_number(today.get("m2m")), parse_number(today.get("charges"))
    if m2m is not None and charges is not None:
        return {"after_charges": round(m2m - charges, 2), "after_charges_reason": None}
    missing = ([] if m2m is not None else [f"today's move is not known ({today.get('m2m_reason') or 'not read'})"]) + \
              ([] if charges is not None else [f"today's charges are not known ({net.get('reason') or 'not worked out'})"])
    return {"after_charges": None, "after_charges_reason": "; ".join(missing)}


M2M_FROM_KITE = "kite"
M2M_WORKED_OUT = "fills"
M2M_DIFF_RUPEES = 1.0   # T-3584: a gap above rupee rounding between Kite's m2m and ours is said in the tile's help


def kite_m2m(kite_read: dict | None, account: str, session: str | None) -> dict:
    """T-3584: Kite's own m2m of ONE account, the sum of its ``net`` rows' ``m2m`` from the last Kite positions read
    (tracker.kite_read). Kite Connect v3 portfolio (https://kite.trade/docs/connect/v3/portfolio/, retrieved
    2026-11-14): m2m = "Mark to market returns (computed based on the last close and the last traded price)"; ``net``
    is "the actual, current net position portfolio" (a contract closed today stays a row with quantity 0). So a carried
    quantity moves from the previous close and a same-day one from its buy, before charges: the figure T-3582's tile
    shows. {"value", "as_of"} or {"value": None, "reason"}: a row without m2m, a book of another session (Kite's
    morning reset not yet seen, ``book_current`` False) or no read is unknown, never 0."""
    body = (kite_read or {}).get("body") or {}
    net = body.get("net")
    if not isinstance(net, list):
        return {"value": None, "reason": "Kite positions not read yet."}
    if (kite_read or {}).get("error"):
        return {"value": None, "reason": "The latest Kite positions read failed."}
    if body.get("book_current") is False or (session and body.get("book_session")
                                             and body["book_session"] != session):
        return {"value": None, "reason": f"Kite's book is the {body.get('book_session') or 'earlier'} session's."}
    read_day = _ist_day(body.get("as_of") or (kite_read or {}).get("at"))
    if session and read_day and read_day > session:
        # T-3811 (live 17 Nov 08:25: "Kite M2M · Mon 16 Nov ₹0 from Kite"): Kite's day figures restart each morning, so
        # a read made on a later calendar day than the session is the new day's book (m2m 0 before any trade), never
        # that session's move
        return {"value": None, "reason": f"Kite's day figures restart each morning: its read of {read_day} is not "
                                         f"the {session} session's move."}
    read = body.get("accounts_read")
    if isinstance(read, list) and account not in read:
        return {"value": None, "reason": "This account's Kite positions were not read in the last pass."}
    rows = [r for r in net if isinstance(r, dict) and (r.get("account_id") or kite_session.PRIMARY_ACCOUNT) == account]
    values = [parse_number(r.get("m2m")) for r in rows]
    if None in values:
        return {"value": None, "reason": "Kite sent a position without its m2m."}
    return {"value": round(sum(values), 2), "as_of": body.get("as_of") or (kite_read or {}).get("at")}


def _m2m(net: dict, kite: dict | None = None) -> dict:
    """T-3582: today's move from the previous close, before charges, apart from the day net. T-3584: Kite's own m2m
    (``kite_m2m``) when it is known, said so (``m2m_source`` kite); else ours (fills_basis.day_net ``m2m.gross``, source
    fills); both known and more than M2M_DIFF_RUPEES apart: ``m2m_difference`` (Kite minus ours) for the help. When no
    figure is a number its reason goes with it, never a 0 in its place."""
    m2m = net.get("m2m") if isinstance(net.get("m2m"), dict) else {}
    ours, theirs = parse_number(m2m.get("gross")), parse_number((kite or {}).get("value"))
    value = theirs if theirs is not None else ours
    gap = round(theirs - ours, 2) if theirs is not None and ours is not None else None
    return {"m2m": value, "m2m_source": None if value is None else M2M_FROM_KITE if theirs is not None else M2M_WORKED_OUT,
            "m2m_worked_out": ours, "m2m_difference": gap if gap is not None and abs(gap) > M2M_DIFF_RUPEES else None,
            "m2m_kite_reason": None if theirs is not None else (kite or {}).get("reason"),
            "m2m_reason": None if value is not None else
            m2m.get("reason") or "Today's move from the previous close is not known for this account yet."}


def _money_word(value: float | None) -> str:
    return "not known" if value is None else "up" if value > 0 else "down" if value < 0 else "flat"


def _day_word(net: dict) -> str:
    state = str(net.get("state") or "")
    if net.get("value") is None:
        return "not known"
    return ("live" if state == "LIVE" else "stale" if net.get("stale") else "closed" if state == "MARKET_CLOSED"
            else _money_word(parse_number(net.get("value"))))


def sync_line(positions: dict, quote: dict | None = None, orders_not_read: dict | None = None) -> dict:
    """When your Kite fills were last read and whether that read worked (the tracker's sync state). ``orders_not_read``
    (T-4081 part 2): the accounts whose order book the order recorder could not read in its last pass (OrderRecorder
    .books_not_read); said by account name, in plain words, even when the positions read was fine."""
    line = _sync_line(positions)
    unread = sorted(orders_not_read or {})
    if not unread or line["word"] in ("failing", "not read yet"):
        return line
    words = " ".join(f"{account_meta(a)['label']}'s orders were not read in the last pass, so its fills and charges may be late."
                     for a in unread)
    return {**line, "word": "partly read", "orders_not_read": unread,
            "help": f"{line['help']} {words}" if line["word"] == "partly read" else words}


def _sync_line(positions: dict) -> dict:
    sync = positions.get("sync") or {}
    ok_at = sync.get("last_ok_sync_at")
    status = sync.get("last_sync_status")
    word = "not read yet" if not ok_at else "ok" if status == "OK" else "failing"
    # T-3844: an account whose positions were not read in the last good pass is said by name, never hidden behind "ok"
    failed = ((sync.get("kite_accounts") or {}).get("failed") or {}) if status == "OK" else {}
    if failed:
        return {"at": ok_at, "word": "partly read", "market": sync.get("market"),
                "accounts_not_read": sorted(failed),
                "help": " ".join(f"{account_meta(a)['label']} not read: {why}." for a, why in sorted(failed.items()))}
    return {"at": ok_at, "word": word, "market": sync.get("market"),
            "help": (sync.get("last_error") or "The last Kite read failed.") if status not in (None, "OK") else
            "Your trades come from Kite automatically; Sync now reads them at once."}

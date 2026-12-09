"""T-3808 (owner 17 Nov 2026: "tell me about target and sl" was answered about SBIN, the panel's sticky subject): what an
Ask question is about, by plain word rules (no AI), and the owner's own open positions and live ideas as served.

Subject, in order:
  1. a contract named in the question or the subject (ask_contract.find_contract, T-3045): that contract;
  2. a question about a trade's levels or state (target, stop / sl, entry, exit, my trade / position, P&L, keeps, R):
     the owner's open positions and live ideas ("own"), narrowed to the share or index the QUESTION names when it
     names one ("sl of nifty"); the panel's subject (the About box, often carried silently from a page) narrows only
     when one of them is on it;
  3. a share or index named in the question (any case: "nifty", "SBIN"), else the panel's subject: that symbol;
  4. a question naming nothing: the market when its words are about the market, else one short clarifying question
     with the open positions and live ideas as choices (never a silent default symbol).
"sl" is stop-loss, never a symbol; "idea" is a word, never the share IDEA, unless written in capitals.

Every figure of a position block is the trades service's own (GET /api/trades/personal/view, the Trades page's one read:
trades/view_parts.open_row); an idea's are the idea store's. Nothing here computes a figure, places, modifies or cancels
an order, or approves a trade."""
from __future__ import annotations

import re
from typing import Any, Callable

from shared.contracts import kite_names

# a question about a trade's own levels or state
_OWN = re.compile(r"\b(?:targets?|tgts?|stop[\s-]?loss(?:es)?|stops?|sls?|entry|entries|exits?|exit\s+plan|"
                  r"my\s+(?:trades?|positions?|options?|calls?|puts?|ideas?|plan)|positions?|open\s+trades?|"
                  r"p\s*&\s*l|pnl|p/l|profit|loss|keeps?|r\s+multiple|trail(?:ing)?)\b", re.IGNORECASE)
_R = re.compile(r"\b\d*(?:\.\d+)?R\b")   # "1.5R", "what R" (capital R only)
# a question about the market as a whole (the NIFTY read stays the answer)
_MARKET = re.compile(r"\b(?:market|markets|index|indices|sector|sectors|nifty|banknifty|sensex|finnifty|midcpnifty|vix|"
                     r"global|today|news|trend|mood|fii|dii|breadth|gift)\b", re.IGNORECASE)
_TOKEN = re.compile(r"[A-Za-z0-9&_.-]+")
# never a symbol when written in small letters (English words that are also F&O names), nor "SL" in any case
_WORDS = frozenset({"IDEA", "IDEAS", "SL", "SLS", "TGT", "R", "ABOUT", "TELL", "ME", "MY", "AND", "THE", "WHAT", "HOW",
                    "TARGET", "TARGETS", "STOP", "ENTRY", "EXIT", "TRADE", "TRADES", "POSITION", "POSITIONS", "NOW", "IS",
                    "OF", "ON", "FOR", "IT", "TODAY", "PLAN", "CALL", "PUT", "OPTION", "OPTIONS", "MARKET", "NEWS",
                    "I", "A", "AI", "IS", "OI", "PCR", "NSE", "BSE", "F&O", "FNO", "ATM", "CE", "PE", "IST", "WHY",
                    "SEBI", "RBI", "US", "GDP", "LTP", "ARE", "ANY", "ALL", "BOTH", "SHOW", "GIVE", "WHERE", "WHEN"})
_NEVER = frozenset({"SL", "SLS", "TGT", "R", "P&L", "PNL"})

OPEN_IDEA_STATUSES = ("TRIGGERED", "ACTIVE", "T1", "T2", "T3")   # ideas.ideas.picks.OPEN_STATUSES: entered, not ended
CLARIFY_NONE = "You have no open trade and no live idea right now. Which share, index or contract do you mean?"
CLARIFY_PICK = "Which one do you mean?"
POSITION_SOURCE = "Trades service: your open positions (the Trades page's figures)"
IDEA_SOURCE = "MarketMind ideas: open ideas of the latest session"
POSITION_FIELDS = ("name", "symbol", "underlying", "side", "product", "qty", "lots", "entry", "now", "stop",
                   "stop_note", "target", "word", "keep", "risk", "plan_exit", "expired", "help", "opened_at", "stop_first",
                   "pnl", "pnl_pct", "pnl_help")   # T-4297: the open P&L the Trades page shows (rupees, % and why it is not known)
# T-4256: a protective hedge's leg: its stop is the PAIR's, a level of the protected future (never a premium), and its
# premium targets are no facts a trader needs; it is told by what it protects, what it cost, what it is worth, its expiry
PROTECTION_WORD = "protection"
PROTECTION_DROPPED = ("stop", "target", "risk", "keep", "stop_first", "plan_exit")


# T-3778: a question about the owner's OWN record (what their closed trades did, by kind): the numbers come from the
# trades service's record read, never from the model
_RECORD = re.compile(r"\b(?:(?:my|your)\s+(?:track\s+)?(?:record|results?|win\s*rates?|hit\s*rates?|history|performance|stats|numbers)"
                     r"|how\s+(?:have|did|am)\s+i\s+(?:do|done|doing|perform|performed|performing)"
                     r"|win\s*rates?|hit\s*rates?|track\s+record|my\s+(?:wins|losses|winners|losers))\b", re.IGNORECASE)
RECORD_SOURCE = "Trades service: your own closed trades by kind (the Trades page's record card)"
RECORD_FIELDS = ("words", "trades", "wins", "losses", "net_total", "avg_net", "win_rate", "worst_loss", "avg_hold_min",
                 "enough", "note")


def asks_about_record(question: str | None) -> bool:
    return bool(_RECORD.search(str(question or "")))


def record_part(body: Any) -> tuple[dict | None, str | None]:
    """(the record part of an Ask card from ``GET /api/trades/personal/record``: per account its trades and its kinds'
    rows as served, picked to the figures an answer needs; the reason when the read gave nothing). A kind under the
    reporting minimum carries counts and rupees and its own 'not enough trades' note, never a rate (that is the
    record read's rule; nothing here computes a figure)."""
    accounts = body.get("accounts") if isinstance(body, dict) else None
    if not isinstance(accounts, list) or not accounts:
        return None, "the trades service sent no record"
    out = []
    for block in accounts:
        if not isinstance(block, dict):
            continue
        meta = block.get("account") if isinstance(block.get("account"), dict) else {}
        rows = [{k: r[k] for k in RECORD_FIELDS if r.get(k) is not None}
                for r in block.get("rows") or [] if isinstance(r, dict)]
        entry = {"trades": block.get("trades"), "rows": rows}
        if len(accounts) > 1 and (meta.get("label") or meta.get("letter")):   # two accounts: each its own record, named
            entry["account"] = str(meta.get("label") or f"Account {meta.get('letter')}")
        out.append(entry)
    if not out:
        return None, "the trades service sent no record"
    return {"available": True, "source": RECORD_SOURCE, "as_of": body.get("as_of"), "label": body.get("label"),
            "min_n": body.get("min_n"), "accounts": out}, None


# T-3778: a question about how the app's IDEAS turned out, by idea type (the paper record: closed ideas priced on live data,
# after costs): the figures are paper_scores.type_records, never the model's. "my ideas" in a question about levels stays "own".
_IDEA_WORD = r"(?:ideas?|alerts?|setups?|signals?|idea\s+types?|families|family|strategies)"
_IDEA_RESULT = (r"(?:outcomes?|results?|record|win\s*rates?|hit\s*rates?|track\s+record|performance|perform(?:ed|s)?|"
                r"work(?:ed|s)?|done|paid|edges?)")   # T-4296: "the edge of my alerts by type" is the same record
_IDEA_OUTCOMES = re.compile(rf"\b(?:{_IDEA_WORD}\W+(?:\w+\W+){{0,4}}?{_IDEA_RESULT}|{_IDEA_RESULT}\W+(?:\w+\W+){{0,4}}?{_IDEA_WORD})\b",
                            re.IGNORECASE)
IDEA_RECORD_SOURCE = "MarketMind paper record: closed ideas priced on live data, after costs, by idea type"
IDEA_RECORD_LABEL = ("PAPER RECORD (not your trades): what each idea type did when followed on one lot, after costs; "
                     "a type under the reporting minimum shows no average")


def asks_about_idea_outcomes(question: str | None) -> bool:
    return bool(_IDEA_OUTCOMES.search(str(question or "")))


def idea_record_part(records: Any, min_n: int, cards: int = 12) -> tuple[dict | None, str | None]:
    """(the idea-outcomes part of an Ask card from ``paper_scores.type_records``: per idea type its closed paper ideas, the
    trading days they came from and, only at ``min_n`` ideas or more, the mean net rupees per lot and mean net R after
    costs; the reason when the record gave nothing). ``cards``: the most types one Ask card carries (most ideas first; a
    display cap, not a trading value). Nothing here computes a result: the means are the ledger's own."""
    none = "no idea has a priced paper outcome yet"
    if not isinstance(records, dict) or not records:
        return None, none
    rows = []
    for key, rec in records.items():
        if not isinstance(key, tuple) or len(key) != 3 or not isinstance(rec, dict) or not isinstance(rec.get("n"), int):
            continue
        family, side, kind = key
        # "bought" / "sold", never "buy" / "sell": an Ask answer carries no trade words (ai's output guard)
        seg = " ".join(w for w in (str(kind).lower(), {"BUY": "bought", "SELL": "sold"}.get(str(side).upper(), str(side).lower())) if w)
        words = str(family).replace("_", " ").lower().capitalize()
        row = {"words": f"{words} ({seg})" if seg else words, "ideas": rec["n"], "days": len(rec.get("sessions") or {}),
               "enough": rec["n"] >= min_n}
        if row["enough"]:
            row["mean_net_rupees"], row["mean_net_r"] = rec.get("mean_net_rupees"), rec.get("mean_net_r")
        else:
            row["note"] = f"Not enough ideas yet to read an average ({rec['n']} of {min_n} ideas)."
        rows.append(row)
    if not rows:
        return None, none
    rows.sort(key=lambda r: (-r["ideas"], r["words"]))
    return {"available": True, "source": IDEA_RECORD_SOURCE, "label": IDEA_RECORD_LABEL, "min_n": min_n,
            "types": len(rows), "rows": rows[:cards]}, None


_IDEAS_WORD = re.compile(r"\b(?:ideas?|alerts?|setups?|signals?)\b", re.IGNORECASE)


def mentions_ideas(question: str | None) -> bool:
    """T-4254: the question is about ideas ("my ideas", "which idea"), so the live ideas answer beside the positions."""
    return bool(_IDEAS_WORD.search(str(question or "")))


def asks_about_own(question: str | None) -> bool:
    text = str(question or "")
    return bool(_OWN.search(text) or _R.search(text))


def asks_about_market(question: str | None) -> bool:
    return bool(_MARKET.search(str(question or "")))


def named_symbol(question: str | None, known_root: Callable[[str], bool]) -> str | None:
    """The share or index the question names: a word in capitals that looks like a symbol (as the panel reads it), or
    any word that is an index or an F&O name ``known_root`` knows and is not an English word of a question."""
    for word in _TOKEN.findall(str(question or "")):
        word = word.rstrip(".")
        upper = word.upper()
        if not upper or upper in _NEVER or not re.search(r"[A-Z]", upper):
            continue
        root = kite_names.index_root(upper)
        if root:
            return root
        capitals = word == upper
        if upper in _WORDS and not capitals:
            continue
        if known_root(upper) or (capitals and len(upper) >= 3 and upper not in _WORDS):
            return upper
    return None


def _distance(side: Any, now: Any, level: Any, toward: bool) -> dict | None:
    """T-4254: how far a level is from the price now, in rupees and % of the price, the way the position moves in its own
    favour (a stop is below a long's price, a target above it; a short is the mirror). Negative: the level is behind the
    price already (a stop touched, a target passed). None when either figure is not a number."""
    if not all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in (now, level)) or not now:
        return None
    sign = -1 if str(side or "BUY").upper() == "SELL" else 1
    rupees = sign * (level - now) if toward else sign * (now - level)
    return {"rupees": round(rupees, 2), "pct": round(rupees / now * 100, 1)}


def _protection(row: dict, groups: dict) -> dict:
    """T-4256: the hedge facts of a protection leg: what it protects, what it cost, what it is worth now, days to expiry,
    and the pair's stop as a level of the protected future (said apart, never as this leg's premium stop)."""
    hedge = row.get("hedge") if isinstance(row.get("hedge"), dict) else {}
    group = groups.get(str(hedge.get("group"))) or {}
    file = row.get("file") if isinstance(row.get("file"), dict) else {}
    time = file.get("time") if isinstance(file.get("time"), dict) else {}
    qty = row.get("qty")
    entry = row.get("entry")
    now = (row.get("now") or {}).get("price") if isinstance(row.get("now"), dict) else None
    out = {"protects": group.get("what") or hedge.get("label") or group.get("label"),
           "covered_at": group.get("covered_at"), "covered_side": group.get("covered_side"),
           "cost": group.get("premium_paid") if group.get("premium_paid") is not None
           else round(entry * qty, 2) if isinstance(entry, (int, float)) and isinstance(qty, (int, float)) else None,
           "worth_now": group.get("protection_now") if group.get("protection_now") is not None
           else round(now * qty, 2) if isinstance(now, (int, float)) and isinstance(qty, (int, float)) else None,
           "days_to_expiry": time.get("dte_trading"), "expiry": file.get("expiry"),
           "future_stop_level": row.get("stop") if isinstance(row.get("stop"), (int, float)) else None}
    return {k: v for k, v in out.items() if v is not None}


def pnl_total(rows: list[dict]) -> dict:
    """T-4297: the sum of the open P&L the Trades page serves for the rows shown ({"pnl_total": rupees}); nothing when any row
    has no P&L (a partial sum would read as the whole)."""
    values = [r.get("pnl") for r in rows]
    if not values or not all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in values):
        return {}
    return {"pnl_total": round(sum(values), 2)}


def position_rows(view: Any) -> tuple[list[dict] | None, str | None]:
    """(the open rows of the Trades page's view, picked to the fields an answer needs, as served; the reason when the
    part could not be read)."""
    parts = view.get("parts") if isinstance(view, dict) else None
    part = parts.get("open") if isinstance(parts, dict) else None
    if not isinstance(part, dict):
        return None, "the trades service sent no open positions part"
    if part.get("state") != "ok":
        return None, str(part.get("reason") or part.get("word") or "your open positions could not be read")
    groups = {str(g.get("id")): g for g in part.get("hedges") or [] if isinstance(g, dict)}
    rows = []
    for row in part.get("rows") or []:
        if not isinstance(row, dict) or row.get("expired"):
            continue
        picked = {k: row[k] for k in POSITION_FIELDS if row.get(k) is not None}
        if row.get("word") == PROTECTION_WORD or row.get("stop_of") == "pair":   # T-4256: told as a hedge, never as a premium stop
            picked = {k: v for k, v in picked.items() if k not in PROTECTION_DROPPED}
            picked["protection"] = _protection(row, groups)
        else:   # T-4254: the distance of the stop and of the next target from the price now
            now = (row.get("now") or {}).get("price") if isinstance(row.get("now"), dict) else None
            to_stop, to_target = _distance(row.get("side"), now, row.get("stop"), False), _distance(row.get("side"), now, row.get("target"), True)
            if to_stop:
                picked["to_stop"] = to_stop
            if to_target:
                picked["to_target"] = to_target
        account = row.get("account") if isinstance(row.get("account"), dict) else {}
        if account.get("label") or account.get("letter"):   # more than one account is served: each row names its own
            picked["account"] = str(account.get("label") or f"Account {account.get('letter')}")
        targets = ((row.get("file") or {}).get("targets") if isinstance(row.get("file"), dict) else None) or []
        picked["targets"] = [] if "protection" in picked else [t for t in targets if isinstance(t, dict)]
        rows.append(picked)
    return rows, None


def idea_rows(ideas: list[dict] | None) -> list[dict]:
    """The open (entered, not ended) ideas of the latest session, newest first, with their own levels as stored."""
    from ideas.explain import idea_direction
    from ideas.ideas.level_check import stop_pair
    from shared.contracts.stop_words import stop_note, stop_words
    out, seen = [], set()
    for i in ideas or []:
        if not isinstance(i, dict) or str(i.get("status") or "").upper() not in OPEN_IDEA_STATUSES:
            continue
        contract = i.get("contract") if isinstance(i.get("contract"), dict) else {}
        # T-4188 (live 19 Nov 2026: 'MUTHOOTFIN Dec 2600 Put' twice with different entry and stop): a contract's later episodes
        # are new ideas on the same contract; one contract is one idea here, its newest
        once = str(contract.get("tradingsymbol") or i.get("symbol") or i.get("idea_id") or "").upper()
        if once in seen:
            continue
        seen.add(once)
        pair = stop_pair(i)   # the one reading of the idea's two stops (the Ideas card reads the same function)
        out.append({k: v for k, v in {
            "idea_id": i.get("idea_id"), "symbol": i.get("symbol"), "tradingsymbol": contract.get("tradingsymbol"),
            "name": contract.get("display_name") or contract.get("tradingsymbol") or i.get("symbol"),
            "status": i.get("status"), "view": idea_direction(i), "entry": i.get("entry"), "stop": pair["stop_now"],
            "stop_at_entry": pair["stop_initial"] if pair["stop_trailed"] else None, "stop_words": stop_words(pair),
            "stop_note": stop_note(pair),
            "targets": [t for t in (i.get("targets") or [])[:5] if isinstance(t, (int, float))],
            "updated_at": i.get("updated_at"), "family": i.get("family")}.items() if v not in (None, "")})
    return out


def is_on(row: dict, symbol: str) -> bool:
    names = (row.get("underlying"), row.get("symbol"), row.get("tradingsymbol"))
    return any(str(n or "").upper() == symbol for n in names)


def narrowed(rows: list[dict], symbol: str | None) -> list[dict]:
    return [r for r in rows if is_on(r, symbol)] if symbol else rows


def choices(positions: list[dict], ideas: list[dict]) -> list[dict]:
    """The clarifying question's choices: each open position and live idea by name, with the symbol that asks about it."""
    out = [{"label": str(p.get("name") or p.get("symbol")), "symbol": p.get("symbol"), "kind": "position"}
           for p in positions if p.get("symbol")]
    out += [{"label": str(i.get("name")), "symbol": i.get("tradingsymbol") or i.get("symbol"), "kind": "idea"}
            for i in ideas if i.get("tradingsymbol") or i.get("symbol")]
    seen, unique = set(), []
    for c in out:
        if c["symbol"] not in seen:
            seen.add(c["symbol"])
            unique.append(c)
    return unique[:8]

"""T-3808 (owner 17 Nov 2026: "tell me about target and sl" was answered about SBIN, with "Price No shares are banned",
"Newest stories ... [3] ·" and ISO dates): Ask about the owner's own open positions and live ideas, and the clean-text
rules every Ask answer passes.

* A card whose ``subject`` is ``own`` (core/ideas/ask_subject.py) carries ``positions`` (each open row as the Trades
  page shows it: entry, now with its time, stop, next target, the target ladder, the money at the stop, what the stop
  keeps, the state word) and ``live_ideas`` (each open idea's entry, stop and targets). The model explains them in two
  to four sentences (trade_desk.ASK_OWN_RULES).
* ``tidy``: an ISO time the model copied is written as the app writes it (Mon 16 Nov, 15:29 IST); a stray citation
  marker ("[3]", a dangling "·") is removed.
* ``clumsy``: a facts-card heading leaked into the prose ("Price No shares ...", "Newest stories The library ..."), the
  same heading twice, or a list marker left in a sentence. A clumsy or failed answer about your own trades is replaced
  by ``template_sentences``: plain sentences built here in code from the served figures, labelled as MarketMind's own
  (``CODE_PROVIDER``), never as AI.
Describes only: nothing here places, sizes or approves a trade, and no sentence tells the owner what to do."""
from __future__ import annotations

import re
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")
CODE_PROVIDER = {"name": "marketmind", "model": None, "location": "code",
                 "label": "Written by MarketMind from the facts above (no AI) · not advice"}
# T-4254 (owner 20 Nov 2026: the answer was a dump of 6 positions and 16 ideas under "Written by MarketMind ... (no AI)", with no
# word that the AI had not answered): code sentences are labelled by WHY the AI's own did not stand
NO_ANSWER = "no_answer"
FAILED_CHECKS = "checks"
CODE_LABELS = {NO_ANSWER: "AI did not answer (model starting): facts only · not advice",
               FAILED_CHECKS: "AI answer did not pass MarketMind's checks: facts only · not advice"}
OWN_SUBJECT = "your open positions and live ideas"
RECORD_SUBJECT = "your own closed trades by kind (your record)"   # T-3778
IDEA_RECORD_SUBJECT = "how the app's ideas turned out, by idea type (the paper record, not your trades)"   # T-3778
MAX_RECORD_SENTENCES = 4  # kinds said per account when the model's own sentences fail (the card lists them all)

# the facts card's own headings (core/web lib/ask-marketmind.ts factRows / FACT_LABEL)
_HEADINGS = ("Price", "Levels", "Market trend", "Live idea", "Live ideas", "Backtest", "Ban list", "Newest stories",
             "Your position", "Your positions", "Contract", "Events before expiry", "What must happen", "Whole market",
             "Facts")
_HEAD = "|".join(re.escape(h) for h in sorted(_HEADINGS, key=len, reverse=True))
# a heading glued to the next sentence's first word ("Price No shares", "Newest stories A news story")
_LEAKED = re.compile(rf"(?:^|[.·:;]\s*|\s)(?:{_HEAD})\s+(?:The|A|An|No|There|It|This|These|Your|MarketMind)\b")
_HEADING_WORD = re.compile(rf"\b(?:{_HEAD})\b")
_MARKER = re.compile(r"\s*\[\d+\](?:\s*\[\d+\])*")
_DANGLING = re.compile(r"(?:\s*[·•|]\s*)+$|^\s*[·•|\-*]\s*")
_ISO_TIME = re.compile(r"\b(\d{4}-\d{2}-\d{2})[T ](\d{2}:\d{2})(?::\d{2}(?:\.\d+)?)?(Z|[+-]\d{2}:?\d{2})?")


# the Trades page's short contract name (core/web components/trades/trades-words.js shortContract, UI spec TO5)
_MONTHS = {m.upper(): m for m in ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")}
_SIDES = {"CE": "Call", "PE": "Put"}
_WEEKLY = re.compile(r"^(\S+) (\d{1,2})(?:st|nd|rd|th) w ([A-Z]{3}) (\d+(?:\.\d+)?) (CE|PE)\b(.*)$")
_MONTHLY = re.compile(r"^(\S+) ([A-Z]{3}) (\d+(?:\.\d+)?) (CE|PE)\b(.*)$")


def short_contract(name: Any) -> str:
    """'NIFTY 17th w NOV 25200 CE' -> 'NIFTY 17 Nov 25200 Call'; 'PAGEIND NOV 32000 CE' -> 'PAGEIND Nov 32000 Call'."""
    text = str(name or "")
    if (w := _WEEKLY.match(text)) and w[3] in _MONTHS:
        return f"{w[1]} {int(w[2])} {_MONTHS[w[3]]} {w[4]} {_SIDES[w[5]]}{w[6]}"
    if (m := _MONTHLY.match(text)) and m[2] in _MONTHS:
        return f"{m[1]} {_MONTHS[m[2]]} {m[3]} {_SIDES[m[4]]}{m[5]}"
    return text


def code_provider(why: str | None = None) -> dict[str, Any]:
    """The provider of sentences MarketMind wrote in code because the AI's did not stand: ``why`` is NO_ANSWER (no text came
    back: a cold model that passed the deadline) or FAILED_CHECKS (text came back and failed a check)."""
    return {**CODE_PROVIDER, "label": CODE_LABELS.get(why or "", CODE_PROVIDER["label"])}


def is_own(facts: dict[str, Any] | None) -> bool:
    """A card about the owner's own data: the open positions and live ideas (``own``) or the record by kind (``record``,
    T-3778). Both skip the library, take no earlier subject and are answered from the served figures only."""
    return isinstance(facts, dict) and facts.get("subject") in ("own", "record")


def is_record(facts: dict[str, Any] | None) -> bool:
    return isinstance(facts, dict) and facts.get("subject") == "record"


def app_time(value: Any) -> str | None:
    """'Mon 16 Nov, 15:29 IST' (the app's way, lib/ist-format.js) from an ISO time; None when it is not one. A time
    with no zone is read as IST (the app's stamps without one are IST)."""
    try:
        at = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    at = at.replace(tzinfo=IST) if at.tzinfo is None else at.astimezone(IST)
    return f"{at:%a} {at.day} {at:%b}, {at:%H:%M} IST"


def tidy(sentence: str) -> str:
    """The sentence with ISO times in the app's words and no stray citation markers or dangling separators."""
    def when(m: re.Match) -> str:
        return app_time(f"{m.group(1)}T{m.group(2)}{m.group(3) or ''}") or m.group(0)
    text = _ISO_TIME.sub(when, sentence or "")
    text = _MARKER.sub("", text)
    text = _DANGLING.sub("", text)
    return re.sub(r"\s{2,}", " ", text).strip()


def clumsy(sentence: str) -> bool:
    """A facts-card heading leaked into the prose, or the same heading written twice."""
    if _LEAKED.search(sentence or ""):
        return True
    found = _HEADING_WORD.findall(sentence or "")
    return len(found) != len(set(found)) and len(found) > 1


def _ladder(row: dict[str, Any]) -> dict[str, Any]:
    """A position row with its target ladder as the target prices and, apart, the ones reached with their time: under
    a 'target' key each price is read as a target by the figure check (as {price, hit_at} it read as a price)."""
    ladder = row.get("targets")
    if not isinstance(ladder, list) or not all(isinstance(t, dict) for t in ladder):
        return row
    out = {k: v for k, v in row.items() if k != "targets"}
    out["targets"] = [t.get("price") for t in ladder if isinstance(t.get("price"), (int, float))]
    reached = [{"target": t.get("price"), "reached_at": t.get("hit_at")} for t in ladder if t.get("hit_at")]
    if reached:
        out["targets_reached"] = reached
    return out


def own_evidence(facts: dict[str, Any], present: dict[str, Any]) -> dict[str, Any]:
    """The facts of a question about your own trades (the positions and live ideas only), times written as the app
    writes them."""
    def walk(v: Any, key: str = "") -> Any:
        if isinstance(v, dict):
            return {k: walk(x, k) for k, x in v.items()}
        if isinstance(v, list):
            return [walk(x, key) for x in v]
        if isinstance(v, str) and (key.endswith("_at") or key in ("at", "as_of")):
            return app_time(v) or v
        return v
    out = {name: walk(part) for name, part in present.items() if name in ("positions", "live_ideas", "record", "idea_record")}
    if isinstance(out.get("positions"), dict):
        out["positions"] = {**out["positions"], "rows": [_ladder(r) for r in out["positions"].get("rows") or []
                                                         if isinstance(r, dict)]}
    return out


def _when(value: Any) -> str | None:
    """An app time from an ISO time, or one already written the app's way."""
    text = str(value or "")
    return app_time(text) or (text if text.endswith(" IST") else None)


def _fixed(v: Any) -> str | None:
    return f"{v:,.2f}" if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _join(parts: list[str | None]) -> str:
    return ", ".join(p for p in parts if p)


def _gap(d: Any) -> str | None:
    """'25.00 (16.6%) away' for a level ahead of the price, 'passed by 5.00' for one already behind it (T-4254)."""
    if not isinstance(d, dict) or not isinstance(d.get("rupees"), (int, float)) or not isinstance(d.get("pct"), (int, float)):
        return None
    return (f"{d['rupees']:,.2f} ({d['pct']:.1f}%) away" if d["rupees"] >= 0 else f"passed by {abs(d['rupees']):,.2f}")


def _hedge_sentence(name: str, row: dict[str, Any]) -> str:
    """T-4256: a protective hedge is told as one: what it protects, what it cost, what it is worth now, days to expiry. Its
    stop is the pair's, a level of the protected future, never a premium stop; it has no premium targets."""
    h = row["protection"] if isinstance(row.get("protection"), dict) else {}
    days = h.get("days_to_expiry")
    cost, worth = _fixed(h.get("cost")), _fixed(h.get("worth_now"))
    parts = [str(h["protects"]) if h.get("protects") else "kept as protection",
             f"cost {cost}" if cost else None, f"worth {worth} now" if worth else None,
             f"{days} trading days to expiry" if isinstance(days, int) and not isinstance(days, bool) else None]
    tail = (f"the pair's stop {_fixed(h['future_stop_level'])} is a level of the future it protects, not of this option's price"
            if _fixed(h.get("future_stop_level")) else None)
    return f"{name}: {_join([*parts, tail])}."


def _position_sentence(row: dict[str, Any]) -> str:
    """One short sentence per open position that answers 'what to do about the stop and the target': the stop in force (and
    where it started when it was moved), how far it is from the price now, what it protects, and the next target with its
    distance (T-4254). Every figure is one the trades service served (core/ideas/ask_subject.position_rows)."""
    now = row.get("now") if isinstance(row.get("now"), dict) else {}
    name = short_contract(row.get("name") or row.get("symbol")) or "Your position"
    if row.get("account"):   # T-4188: with two Kite accounts each position says whose it is
        name = f"{row['account']}, {name}"
    if isinstance(row.get("protection"), dict):
        return _hedge_sentence(name, row)
    stop = _fixed(row.get("stop"))
    first = _fixed(row.get("stop_first"))
    risk = row.get("risk") if isinstance(row.get("risk"), dict) else {}
    at_stop = _join([_gap(row.get("to_stop")), risk.get("text")])
    stop_text = (f"stop {stop}" + (f" (moved from {first})" if first else "") + (f", {at_stop}" if at_stop else "")
                 if stop else "no stop set")
    target = _fixed(row.get("target"))
    gap = _gap(row.get("to_target"))
    target_text = (f"next target {target}" + (f", {gap}" if gap else "")) if target else None
    price = f"now {_fixed(now.get('price'))}" if _fixed(now.get("price")) else None
    state = f"state: {row.get('word')}" if row.get("word") and row.get("word") != "hold" else None
    pnl = f"open P&L {_rupees(row.get('pnl'))}" if _rupees(row.get("pnl")) else None   # T-4297: the Trades page's figure
    return f"{name}{f' ({price})' if price else ''}: {_join([pnl, stop_text, target_text, state])}."


def _idea_sentence(row: dict[str, Any]) -> str:
    name = short_contract(row.get("name") or row.get("symbol")) or "an idea"
    targets = [t for t in (_fixed(v) for v in row.get("targets") or []) if t]
    when = _when(row.get("updated_at"))
    body = _join([f"entry {_fixed(row.get('entry'))}" if _fixed(row.get("entry")) else None,
                  (f"stop {row['stop_words']}" if row.get("stop_words") else f"stop {_fixed(row.get('stop'))}" if _fixed(row.get("stop")) else None),
                  f"targets {', '.join(targets)}" if targets else None,
                  f"status {str(row.get('status')).lower()}" if row.get("status") else None,
                  f"as of {when}" if when else None])
    return f"Live idea {name}: {body}." if body else f"Live idea {name}."


def _rupees(v: Any) -> str | None:
    return f"{'-' if v < 0 else ''}Rs {abs(v):,.2f}" if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _record_sentence(row: dict[str, Any], account: str | None) -> str:
    """One kind of the record: its trades, what won and lost, the net after charges, and the win rate only when the record
    read gave one (a kind under the reporting minimum says so in the read's own words, never a rate)."""
    name = f"{account}, {row.get('words')}" if account else str(row.get("words") or "Your trades")
    parts = [f"{row['trades']} trades" if isinstance(row.get("trades"), int) else None,
             f"{row['wins']} won and {row['losses']} lost" if isinstance(row.get("wins"), int) and isinstance(row.get("losses"), int) else None,
             f"{_rupees(row['net_total'])} net after charges" if _rupees(row.get("net_total")) else None]
    rate = (f"win rate {round(row['win_rate'] * 100)}%" if isinstance(row.get("win_rate"), (int, float))
            else str(row["note"]).rstrip(".") if row.get("note") else None)
    return f"{name}: {_join([*parts, rate])}."


def _idea_record_sentence(row: dict[str, Any]) -> str:
    """One idea type of the paper record: its closed ideas and days, and the averages only when the read gave them (a type
    under the reporting minimum says so in the read's own words, never an average)."""
    parts = [f"{row['ideas']} ideas" if isinstance(row.get("ideas"), int) else None,
             f"over {row['days']} days" if isinstance(row.get("days"), int) else None]
    if isinstance(row.get("mean_net_rupees"), (int, float)) and isinstance(row.get("mean_net_r"), (int, float)):
        tail = f"on average {_rupees(row['mean_net_rupees'])} per lot ({row['mean_net_r']:+.2f} R) after costs"
    else:
        tail = str(row["note"]).rstrip(".") if row.get("note") else None
    return f"{row.get('words') or 'An idea type'}: {_join([_join(parts), tail])}."


def template_sentences(facts_items: dict[str, Any]) -> list[str]:
    """One plain sentence per open position and live idea (and, for a question about your record, per kind; for one about
    how the ideas turned out, per idea type), from the served figures only (no AI)."""
    out = []
    ideas = facts_items.get("idea_record") if isinstance(facts_items, dict) else None
    if isinstance(ideas, dict):   # T-3778: how the idea types turned out (the paper record, not your trades)
        return [_idea_record_sentence(r) for r in (ideas.get("rows") or [])[:MAX_RECORD_SENTENCES] if isinstance(r, dict)]
    record = facts_items.get("record") if isinstance(facts_items, dict) else None
    if isinstance(record, dict):
        for a in [a for a in record.get("accounts") or [] if isinstance(a, dict)]:
            for row in (a.get("rows") or [])[:MAX_RECORD_SENTENCES]:
                if isinstance(row, dict):
                    out.append(_record_sentence(row, a.get("account")))
        return out
    for name, build in (("positions", _position_sentence), ("live_ideas", _idea_sentence)):
        part = facts_items.get(name) if isinstance(facts_items, dict) else None
        total = _rupees(part.get("pnl_total")) if name == "positions" and isinstance(part, dict) else None
        if total:   # T-4297: the lead of an answer about open positions: what they are worth now, in total
            out.append(f"Your open positions are {total} in total (open P&L).")
        for row in (part or {}).get("rows") or [] if isinstance(part, dict) else []:
            if isinstance(row, dict):
                out.append(build(row))
    return out

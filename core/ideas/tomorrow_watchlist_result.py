"""T-3098 (owner 6 Nov 2026: "on our Tomorrows watchlist can we put some matrix like how the share performed at the end of
the day?"): how each pick of a list did on the session it was picked for, from the recorded closed day candles
(idea_daily_bars: market-data's Kite day candles, stored after the close; no Kite call here). Pure: no store, no clock
of its own (``now`` comes in, every time-of-day answer is shared.session's). Display only: no gate, sizing or order path
reads it. RESEARCH, advisory only.

"Worked" here is a plain description of the day, not a tested rule: the first level the pick named was reached AND the
day closed beyond it. A list names a level, not a target or a stop; those exist only on the ideas a pick became (the
fired record), and are reported from there.
"""
from __future__ import annotations

from collections import Counter
from datetime import date, datetime, timedelta
from typing import Mapping

import shared.session
from shared.contracts.kite_history import close_moved
from shared.contracts.money import MINUS, rupees

WORKED, FADED, NOT_REACHED, UNKNOWN = "WORKED", "FADED", "NOT_REACHED", "UNKNOWN"
VERDICT_WORDS = {WORKED: "Worked", FADED: "Did not hold", NOT_REACHED: "Level not reached", UNKNOWN: "No result"}
_VERDICT_ORDER = {WORKED: 0, FADED: 1, NOT_REACHED: 2, UNKNOWN: 3}
SOURCE = "Recorded day candles from market data (Kite)"
PLAN_NOTE = ("The list names a level to watch, not a target or a stop. Target and stop results come from the ideas a "
             "share became, on paper.")
HISTORY_LISTS = 10           # how many closed lists the "over time" line covers
USUAL_VOLUME_SESSIONS = 20   # the same 20 sessions before the day as equity.daily_contexts' avg_volume20
BARS_LOOKBACK_DAYS = 45      # calendar days of day candles a read needs before the oldest list: 20 sessions, with holidays
CLOSE_CORRECTED_PCT = 0.5    # the stored close before the day differs this much from the list's close: the card says it was corrected
# How a share has moved against the side the pick named: the same words on the live line and on a closed list's result.
WITH_CALL, AGAINST_CALL, NO_CALL, FLAT = "with the call", "against the call", "no call", "no move yet"


def price(value: float) -> str:
    return f"{value:,.2f}"


def day_words(iso: str) -> str:
    """'Fri 6 Nov'."""
    d = date.fromisoformat(iso)
    return f"{d:%a} {d.day} {d:%b}"


def signed(value: float, digits: int = 2) -> str:
    """'+1.25%', '−0.40%'; a value that rounds to zero has no sign ('0.0%', never '−0.0%')."""
    rounded = round(value, digits)
    if rounded == 0:
        return f"{0:.{digits}f}%"
    return f"{rounded:+.{digits}f}%".replace("-", MINUS)


def direction(pick_type: Mapping) -> str:
    """'up' or 'down': which way this idea type needs the price to go. A stock's side says it; an option type is always
    a BUY (of a call or a put), so its family says it."""
    if str(pick_type.get("kind")) == "EQUITY":
        return "up" if str(pick_type.get("side")) == "BUY" else "down"
    return "down" if str(pick_type.get("family") or "").endswith("BREAKDOWN") else "up"


def ways(pick: Mapping) -> list[str]:
    """The sides the pick names: its first level's side, both on a mixed day that names both."""
    types = [t for t in pick.get("types") or [] if t.get("level") is not None]
    if not types:
        return []
    seen = {direction(t) for t in types}
    return ["up", "down"] if pick.get("direction_note") and len(seen) > 1 else [direction(types[0])]


def call_words(pick: Mapping) -> str:
    """'PE, bearish', 'CE, bullish', or both on a mixed day: the side at a glance. '' with no level."""
    named = ways(pick)
    if len(named) > 1:
        return "CE or PE, could go either way"
    return "" if not named else "CE, bullish" if named[0] == "up" else "PE, bearish"


def call_word(pick: Mapping, move_pct: float | None) -> str:
    """The move against the pick's one side, in words: a pick with no side or both sides makes no call."""
    named = ways(pick)
    if len(named) != 1 or move_pct is None:
        return NO_CALL
    if round(move_pct, 1) == 0:   # as shown: one decimal
        return FLAT
    return WITH_CALL if (move_pct > 0) == (named[0] == "up") else AGAINST_CALL


def readjusted(pick: Mapping, listed_bar) -> bool:
    """The stored candle of the day the list was made from was rewritten after the list (a split or bonus): an adjustment
    moves the whole bar, so both the high and the low the list holds differ. Kite corrects the evening's day candle in close
    and volume alone (shared.contracts.kite_history.candle_readjusted, measured on the 6 Nov 2026 copy), so a close that
    differs says nothing. A list without its high and low, or no stored candle for that day, shows no adjustment."""
    if listed_bar is None:
        return False
    held = [(pick.get(key), stored) for key, stored in (("day_high", listed_bar.high), ("day_low", listed_bar.low))
            if pick.get(key) is not None]
    return bool(held) and all(close_moved(listed, stored) for listed, stored in held)


def _level_state(pick_type: Mapping, bar) -> tuple[bool, bool]:
    """(reached, closed beyond) of one named level on the day's candle."""
    level = float(pick_type["level"])
    if direction(pick_type) == "up":
        return bar.high >= level, bar.close >= level
    return bar.low <= level, bar.close <= level


def _verdict_words(verdict: str, pick_type: Mapping, bar) -> str:
    level = price(float(pick_type["level"]))
    up = direction(pick_type) == "up"
    way, back = ("above", "below") if up else ("below", "above")
    if verdict == WORKED:
        return f"Went {way} {level} and closed {way} it."
    if verdict == FADED:
        return f"Went {way} {level} but closed back {back} it."
    extreme = f"The high was {price(bar.high)}" if up else f"The low was {price(bar.low)}"
    return f"Never went {way} {level}. {extreme}."


def _usual_volume(before: list) -> float | None:
    """The mean volume of the 20 sessions before the day; None with fewer (the same rule as avg_volume20)."""
    if len(before) < USUAL_VOLUME_SESSIONS:
        return None
    mean = sum(float(b.volume or 0) for b in before[-USUAL_VOLUME_SESSIONS:]) / USUAL_VOLUME_SESSIONS
    return mean or None


_IDEA_WORDS = {"TARGET_HIT": "reached its target", "STOP_HIT": "hit its stop", "MANAGED_PROFIT_EXIT": "closed early in profit"}


def _idea_words(idea: Mapping) -> str:
    state = idea.get("state")
    if state in _IDEA_WORDS:
        return _IDEA_WORDS[state]
    net = idea.get("net_rupees_1_lot")
    return "no result recorded" if net is None else "ended in profit" if net > 0 else "ended in a loss" if net < 0 else "ended flat"


def idea_text(record: Mapping | None) -> str:
    """What became of the ideas a pick gave (the fired record of its session); '' before that record is made."""
    if not record:
        return ""
    ideas = record.get("ideas") or []
    if not ideas:
        return "It did not become an idea."
    n = len(ideas)
    parts = ", ".join(f"{k} {words}" for words, k in Counter(_idea_words(i) for i in ideas).items())
    return f"It became {n} idea{'' if n == 1 else 's'} on paper: {parts}."


def pick_result(pick: Mapping, bars: list, target: str, fired_record: Mapping | None = None,
                built_from: str | None = None) -> dict:
    """One pick on its session. ``bars``: this name's day candles in session order. ``built_from``: the session the list
    was made from (None: the last candle before ``target``)."""
    day = date.fromisoformat(target)
    base = {"symbol": pick.get("symbol"), "rank": pick.get("rank"), "ideas_text": idea_text(fired_record)}
    bar = next((b for b in bars if b.session == day), None)
    if bar is None or not all(isinstance(v, (int, float)) for v in (bar.open, bar.high, bar.low, bar.close)):
        return {**base, "measured": False, "verdict": UNKNOWN, "verdict_word": VERDICT_WORDS[UNKNOWN], "metrics": [],
                "verdict_text": "No day candle is recorded for this share.", "change_pct": None, "with_pick_pct": None}
    before = [b for b in bars if b.session < day]
    listed_close = pick.get("close")
    prev_close = before[-1].close if before else listed_close
    change = (bar.close - prev_close) / prev_close * 100.0 if prev_close else None
    open_close = (bar.close - bar.open) / bar.open * 100.0 if bar.open else None
    usual = _usual_volume(before)
    vol_x = float(bar.volume or 0) / usual if usual and bar.volume else None
    types = list(pick.get("types") or [])
    first = types[0] if types else None
    made_from = date.fromisoformat(built_from) if built_from else before[-1].session if before else None
    adjusted = readjusted(pick, next((b for b in before if b.session == made_from), None))
    corrected = not adjusted and bool(listed_close and prev_close) \
        and abs(prev_close - listed_close) / listed_close * 100.0 > CLOSE_CORRECTED_PCT
    metrics = [{"label": "Day's change", "value": "not known" if change is None else
                f"{signed(change)} from {price(prev_close)}"},
               {"label": "Open to close", "value": "not known" if open_close is None else
                f"{signed(open_close)} ({price(bar.open)} to {price(bar.close)})"},
               {"label": "High and low", "value": f"{price(bar.high)} and {price(bar.low)}"},
               {"label": "Volume", "value": f"{vol_x:.1f} times its usual" if vol_x is not None else
                "No volume for an index" if pick.get("segment") == "INDEX" else "Usual volume not known"}]
    verdict, words, with_pick, also = UNKNOWN, "The list named no level for this share.", None, []
    if first is not None and first.get("level") is not None:
        up = direction(first) == "up"
        if change is not None:
            with_pick = change if up else -change
        if adjusted:
            words = "Prices were adjusted after the list was made (a split or bonus), so its level cannot be compared."
        else:
            reached, beyond = _level_state(first, bar)
            verdict = NOT_REACHED if not reached else WORKED if beyond else FADED
            words = _verdict_words(verdict, first, bar)
            level = float(first["level"])
            gap = abs(bar.close - level) / level * 100.0 if level else 0.0
            metrics.append({"label": "Close against the level", "value":
                            f"{gap:.2f}% {'above' if bar.close >= level else 'below'} {price(level)}"})
            if reached and (bar.open >= level if up else bar.open <= level):
                words += " It opened past the level."
            for t in types[1:]:
                if t.get("level") is None:
                    continue
                hit, held = _level_state(t, bar)
                state = "not reached" if not hit else "reached, closed beyond it" if held else "reached, closed back"
                also.append(f"Also watched {price(float(t['level']))}: {state}.")
            if corrected:
                also.append(f"The close the list saw, {price(float(listed_close))}, was corrected to {price(prev_close)} "
                            "after the list was made. The level stands as listed.")
    move = {"call": call_words(pick), "pct": None if change is None else round(change, 2), "word": call_word(pick, change),
            "since": f"since {before[-1].session:%a} close" if before else "", "at": f"{day_words(target)} close"}
    return {**base, "move": move, "measured": True, "verdict": verdict, "verdict_word": VERDICT_WORDS[verdict], "verdict_text": words,
            "also": also, "metrics": metrics, "change_pct": None if change is None else round(change, 2),
            "open_to_close_pct": None if open_close is None else round(open_close, 2), "with_pick_pct":
            None if with_pick is None else round(with_pick, 2), "high": bar.high, "low": bar.low, "close": bar.close,
            "volume_x": None if vol_x is None else round(vol_x, 2), "level_adjusted": adjusted}


def _mean(values: list) -> float | None:
    return round(sum(values) / len(values), 2) if values else None


def list_summary(results: list[dict], session: str) -> dict:
    """How one list did: counted over the picks whose level could be judged; the averages over every measured pick."""
    measured = [r for r in results if r["measured"]]
    judged = [r for r in results if r["verdict"] != UNKNOWN]
    worked = sum(1 for r in judged if r["verdict"] == WORKED)
    reached = worked + sum(1 for r in judged if r["verdict"] == FADED)
    avg_change = _mean([r["change_pct"] for r in measured if r["change_pct"] is not None])
    avg_with = _mean([r["with_pick_pct"] for r in measured if r["with_pick_pct"] is not None])
    # T-4307 item 4 (live 20 Nov: '3 of 16 worked. 14 reached their level.' read as a contradiction): 'worked' is defined in
    # the same sentence (reached the level AND closed beyond it); the rest that reached it closed back
    text = [f"{day_words(session)} list: {worked} of {len(judged)} worked (reached their level and closed beyond it)."]
    if reached > worked:
        text.append(f"{reached - worked} more reached their level but closed back.")
    if avg_change is not None:
        text.append(f"The average share moved {signed(avg_change)} on the day.")
    if avg_with is not None:
        text.append(f"The average move the way the pick pointed was {signed(avg_with)}.")
    missing = len(results) - len(judged)
    if missing:
        text.append(f"{missing} could not be judged.")
    return {"session": session, "day": day_words(session), "count": len(results), "measured": len(measured),
            "judged": len(judged), "worked": worked, "reached": reached, "avg_change_pct": avg_change,
            "avg_with_pick_pct": avg_with, "text": " ".join(text)}


def day_is_final(target: date, now: datetime) -> bool:
    """The day's candle cannot change any more (shared.session): an earlier session, or today once its day candles have
    settled. An unverified day fails closed."""
    current = shared.session.session_of(now)
    if current is None or target > current:
        return False
    return target < current or shared.session.settled_since(now, day_bars=True) is not None


def not_yet_note(target: str, now: datetime) -> str:
    """Why a list has no result, in one sentence."""
    day = date.fromisoformat(target)
    words = day_words(target)
    try:
        opens = shared.session.session_open_at(day)
        final = day_is_final(day, now)
    except Exception:  # noqa: BLE001 - an unreadable calendar is said, never guessed
        return f"No result yet: the market calendar cannot confirm {words}."
    if opens is not None and now < opens:
        return f"No result yet: this list is for {words}, and that session has not opened."
    if not final:
        return f"No result yet: {words} is not over. The result comes after the close."
    return f"No result yet: the close of {words} is not recorded yet."


def _fired_record(row: Mapping, symbol) -> Mapping | None:
    fired = row.get("fired")
    if not fired:
        return None
    return next((p for p in fired.get("picks") or [] if p.get("symbol") == symbol), {"ideas": []})


def measure_list(row: Mapping, bars: Mapping[str, list]) -> tuple[list[dict], dict]:
    """(results best first, summary) of one stored list on its session."""
    body = row["body"]
    target = body["target_session"]
    results = [pick_result(p, bars.get(p.get("daily_key")) or [], target, _fired_record(row, p.get("symbol")), body.get("built_from"))
               for p in body.get("picks") or []]
    summary = list_summary(results, target)
    results.sort(key=lambda r: (_VERDICT_ORDER[r["verdict"]], -(r["with_pick_pct"] if r["with_pick_pct"] is not None else -1e9),
                                str(r["symbol"])))
    return results, summary


def bars_wanted(rows: list[Mapping]) -> tuple[list[str], date] | None:
    """(the day-candle names, the first day) a read needs for these lists; None without a list."""
    if not rows:
        return None
    keys = sorted({str(p["daily_key"]) for r in rows for p in r["body"].get("picks") or [] if p.get("daily_key")})
    oldest = min(date.fromisoformat(r["body"]["target_session"]) for r in rows)
    return keys, oldest - timedelta(days=BARS_LOOKBACK_DAYS)


def block(rows: list[Mapping] | None, bars: Mapping[str, list] | None, bars_error: str | None, now: datetime) -> dict:
    """The page's results: {state, note, ...}. ``rows``: stored lists, newest first. READY = the newest list with a
    measured day in full and the older ones as one line each; NONE = no list has run yet; UNAVAILABLE = the candles
    could not be read. ``note`` says why the NEWEST list has no result yet ('' when it is the one shown)."""
    rows = list(rows or [])
    newest = rows[0]["body"]["target_session"] if rows else None
    if bars_error or bars is None:
        return {"state": "UNAVAILABLE", "note": "Results could not be read: the recorded day candles did not answer."}
    latest, history, groups = None, [], None
    for row in rows:
        target = row["body"]["target_session"]
        try:
            final = day_is_final(date.fromisoformat(target), now)
        except Exception:  # noqa: BLE001 - an unreadable calendar: not shown as a result (fail closed)
            final = False
        if not final:
            continue
        results, summary = measure_list(row, bars)
        if not summary["measured"]:
            continue
        if latest is None:
            latest = (results, summary)
        if len(history) < HISTORY_LISTS:
            history.append(summary)
            if (row.get("fired") or {}).get("groups"):   # T-3216: the lists recorded with their groups
                groups = add_groups(groups, row["fired"]["groups"])
    note = not_yet_note(newest, now) if newest and (latest is None or latest[1]["session"] != newest) else ""
    if latest is None:
        return {"state": "NONE", "note": note or "No list has run yet."}
    results, summary = latest
    judged = sum(h["judged"] for h in history)
    worked = sum(h["worked"] for h in history)
    n = len(history)
    over_time = {"lists": n, "judged": judged, "worked": worked, "rows": [
        {"session": h["session"], "text": f"{h['day']}: {h['worked']} of {h['judged']} worked"
         + ("" if h["avg_with_pick_pct"] is None else f", {signed(h['avg_with_pick_pct'])} the way the pick pointed")}
        for h in history], "text": f"Last {n} list{'' if n == 1 else 's'}: {worked} of {judged} worked.",
        "groups": groups, "groups_text": groups_words(groups)}
    return {"state": "READY", "note": note, "session": summary["session"], "title": f"How {summary['day']}'s list did",
            "as_of": f"At the close of {summary['day']}", "source": SOURCE, "plan_note": PLAN_NOTE, "summary": summary,
            "picks": results, "over_time": over_time}


GROUP_NAMES = (("listed", "Ideas on the list's names"), ("rest", "Every other idea"))
GROUP_NOTE = "Paper results after costs, not a tested edge."


def _group_words(name: str, g: Mapping) -> str:
    n, won, lost = (int(g.get(x) or 0) for x in ("n", "won", "lost"))
    text = f"{name}: {n}"
    if n:
        net = float(g.get("net_rupees_1_lot") or 0.0)
        text += (f", {won} made money, {lost} lost, together {rupees(net, signed=True)} per lot"
                 f" ({rupees(net / n, signed=True)} an idea)")
    return text + "."


def add_groups(total: Mapping | None, g: Mapping | None) -> dict:
    """Two group records summed (``fired['groups']`` of several lists)."""
    out = {k: dict(v) for k, v in (total or {}).items()}
    for key, part in (g or {}).items():
        have = out.setdefault(key, {"n": 0, "won": 0, "lost": 0, "net_rupees_1_lot": 0.0})
        for field in ("n", "won", "lost", "net_rupees_1_lot"):
            have[field] = round(have.get(field, 0) + (part.get(field) or 0), 2)
    return out


def groups_words(groups: Mapping | None) -> str:
    """T-3216: the ideas on the list's names against every other idea of the session, in short sentences, always with
    their counts and the plain label (a small group says so by its number). '' for a record made before the groups or a
    session with no idea at all."""
    if not isinstance(groups, Mapping) or not all(isinstance(groups.get(k), Mapping) for k, _ in GROUP_NAMES):
        return ""
    if not any(int(groups[k].get("n") or 0) for k, _ in GROUP_NAMES):
        return ""
    return " ".join([_group_words(name, groups[key]) for key, name in GROUP_NAMES] + [GROUP_NOTE])


def fired_words(session: str, fired: Mapping) -> str:
    """The fired record of a list in short sentences, from its numbers."""
    n, k, won, lost = (int(fired.get(x) or 0) for x in ("count", "fired", "won", "lost"))
    text = f"{day_words(session)} list: {k} of {n} share{'' if n == 1 else 's'} became ideas."
    if k:
        text += f" On paper {won} made money and {lost} lost."
        net = fired.get("net_rupees_1_lot")
        if net:
            text += f" Together {rupees(float(net), signed=True)} per lot."
    return text
